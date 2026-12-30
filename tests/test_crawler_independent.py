"""Pruebas independientes del revisor (Persona B) para M1 (crawler)."""

import csv
import sys
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src import crawler

HOME = "https://books.toscrape.com/"
PAGE_TWO = f"{HOME}catalogue/page-2.html"
PAGE_THREE = f"{HOME}catalogue/page-3.html"
BOOK_ONE = f"{HOME}catalogue/book-one_1/index.html"
BOOK_TWO = f"{HOME}catalogue/book-two_2/index.html"
BOOK_THREE = f"{HOME}catalogue/book-three_3/index.html"
MANIFEST_PATH = Path(__file__).resolve().parent.parent / "data" / "raw" / "urls.csv"


def card(href: str) -> str:
    return f'<article class="product_pod"><h3><a href="{href}">Libro</a></h3></article>'


def next_link(href: str) -> str:
    return f'<li class="next"><a href="{href}">Siguiente</a></li>'


def make_response(
    html: str,
    status: int = 200,
    content_type: str = "text/html; charset=utf-8",
    extra_headers: dict[str, str] | None = None,
) -> SimpleNamespace:
    headers = {"Content-Type": content_type}
    if extra_headers:
        headers.update(extra_headers)
    return SimpleNamespace(
        content=html.encode("utf-8"),
        status_code=status,
        headers=headers,
    )


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> Mock:
    mock_sleep = Mock()
    monkeypatch.setattr(crawler, "sleep", mock_sleep)
    return mock_sleep


def test_duplicate_book_across_pages_keeps_first_catalogue_url(tmp_path: Path) -> None:
    session = Mock()
    session.get.side_effect = [
        make_response(card("catalogue/book-one_1/index.html") + next_link("catalogue/page-2.html")),
        make_response(card("book-one_1/index.html#dup") + card("book-two_2/index.html")),
    ]

    report = crawler.crawl(session, tmp_path)

    assert report == crawler.CrawlReport(pages_saved=2, books_found=2, duplicates=1)
    with (tmp_path / "urls.csv").open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert [row["source_url"] for row in rows] == [BOOK_ONE, BOOK_TWO]
    assert rows[0]["catalogue_url"] == HOME
    assert rows[1]["catalogue_url"] == PAGE_TWO
    requested_urls = [c.args[0] for c in session.get.call_args_list]
    assert requested_urls == [HOME, PAGE_TWO]


def test_final_page_without_next_never_fetches_books(tmp_path: Path, no_sleep: Mock) -> None:
    session = Mock()
    session.get.return_value = make_response(
        card("catalogue/book-one_1/index.html") + card("catalogue/book-two_2/index.html")
    )

    report = crawler.crawl(session, tmp_path)

    assert report == crawler.CrawlReport(pages_saved=1, books_found=2, duplicates=0)
    assert [c.args[0] for c in session.get.call_args_list] == [HOME]
    no_sleep.assert_not_called()


def test_three_page_cycle_terminates(tmp_path: Path) -> None:
    session = Mock()
    session.get.side_effect = [
        make_response(card("catalogue/book-one_1/index.html") + next_link("catalogue/page-2.html")),
        make_response(card("book-two_2/index.html") + next_link("page-3.html")),
        make_response(card("book-three_3/index.html") + next_link("page-2.html")),
    ]

    report = crawler.crawl(session, tmp_path)

    assert report == crawler.CrawlReport(pages_saved=3, books_found=3, duplicates=0)
    assert [c.args[0] for c in session.get.call_args_list] == [HOME, PAGE_TWO, PAGE_THREE]


@pytest.mark.parametrize(
    ("status", "extra_headers", "expected", "unexpected"),
    [
        (404, None, "HTTP 404", "Retry-After"),
        (429, {"Retry-After": "30"}, "Retry-After: 30", None),
    ],
)
def test_http_404_and_429_retry_after(
    tmp_path: Path,
    status: int,
    extra_headers: dict[str, str] | None,
    expected: str,
    unexpected: str | None,
) -> None:
    session = Mock()
    session.get.return_value = make_response("", status=status, extra_headers=extra_headers)

    report = crawler.crawl(session, tmp_path)

    assert report.error is not None
    assert f"HTTP {status}" in report.error
    assert expected in report.error
    if unexpected:
        assert unexpected not in report.error
    assert report.pages_saved == 0
    assert not (tmp_path / "urls.csv").exists()


@pytest.mark.parametrize(
    ("href", "expected"),
    [
        ("http://books.toscrape.com/catalogue/book-one_1/index.html", None),
        ("https://sub.books.toscrape.com/catalogue/book-one_1/index.html", None),
        ("https://books.toscrape.com:8443/catalogue/book-one_1/index.html", None),
        ("catalogue/book.v2_1/index.html", None),
        ("catalogue/book-one_1/index.html?edition=2#details", f"{BOOK_ONE}?edition=2"),
    ],
)
def test_resolve_link_scope_and_normalization(href: str, expected: str | None) -> None:
    assert crawler.resolve_link(HOME, href, crawler.BOOK_PATH) == expected


def test_page_one_alias_is_kept_distinct_from_root() -> None:
    """Documenta el comportamiento actual observado en revisión: page-1.html no se colapsa a /."""
    resolved = crawler.resolve_link(HOME, "catalogue/page-1.html", crawler.CATALOGUE_PATH)
    assert resolved == f"{HOME}catalogue/page-1.html"
    assert resolved != HOME


def test_main_cli_exit_codes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ok_session = Mock()
    ok_session.headers = {}
    ok_session.get.return_value = make_response(card("catalogue/book-one_1/index.html"))
    ok_ctx = Mock()
    ok_ctx.__enter__ = Mock(return_value=ok_session)
    ok_ctx.__exit__ = Mock(return_value=False)

    monkeypatch.setattr(crawler, "Session", Mock(return_value=ok_ctx))
    monkeypatch.setattr(sys, "argv", ["crawler", "--output-dir", str(tmp_path / "ok")])
    assert crawler.main() == 0
    captured = capsys.readouterr()
    assert "URLs únicas de fichas: 1" in captured.out

    fail_session = Mock()
    fail_session.headers = {}
    fail_session.get.return_value = make_response("", status=500)
    fail_ctx = Mock()
    fail_ctx.__enter__ = Mock(return_value=fail_session)
    fail_ctx.__exit__ = Mock(return_value=False)

    monkeypatch.setattr(crawler, "Session", Mock(return_value=fail_ctx))
    monkeypatch.setattr(sys, "argv", ["crawler", "--output-dir", str(tmp_path / "fail")])
    assert crawler.main() == 1
    captured = capsys.readouterr()
    assert "HTTP 500" in captured.err


def test_committed_manifest_integrity() -> None:
    assert MANIFEST_PATH.is_file()
    with MANIFEST_PATH.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == list(crawler.MANIFEST_FIELDS)
        rows = list(reader)

    assert len(rows) == crawler.EXPECTED_BOOKS
    assert len({row["doc_id"] for row in rows}) == crawler.EXPECTED_BOOKS
    assert len({row["source_url"] for row in rows}) == crawler.EXPECTED_BOOKS
    assert len({row["catalogue_url"] for row in rows}) == 50
    for row in rows:
        assert len(row["doc_id"]) == 64
        assert row["doc_id"] == sha256(row["source_url"].encode("utf-8")).hexdigest()
        assert crawler.resolve_link(HOME, row["source_url"], crawler.BOOK_PATH) == row["source_url"]
        assert (
            crawler.resolve_link(HOME, row["catalogue_url"], crawler.CATALOGUE_PATH)
            == row["catalogue_url"]
        )
        assert datetime.fromisoformat(row["discovered_at"]).utcoffset() == timedelta(0)
