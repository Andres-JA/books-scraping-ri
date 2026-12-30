import csv
from datetime import datetime, timedelta
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from requests.exceptions import Timeout

from src import crawler

HOME = "https://books.toscrape.com/"
PAGE_TWO = f"{HOME}catalogue/page-2.html"
BOOK_ONE = f"{HOME}catalogue/book-one_1/index.html"
BOOK_TWO = f"{HOME}catalogue/book-two_2/index.html?edition=first&lang=en"


def card(href):
    return f'<article class="product_pod"><h3><a href="{href}">Libro</a></h3></article>'


def next_link(href):
    return f'<li class="next"><a href="{href}">Siguiente</a></li>'


def response(html, status=200, content_type="text/html; charset=utf-8"):
    return SimpleNamespace(
        content=html.encode("utf-8"),
        status_code=status,
        headers={"Content-Type": content_type},
    )


@pytest.fixture(autouse=True)
def pause(monkeypatch):
    mock_sleep = Mock()
    monkeypatch.setattr(crawler, "sleep", mock_sleep)
    return mock_sleep


def test_relative_pagination_and_manifest(tmp_path, pause):
    first_page = response(
        card("catalogue/book-one_1/index.html")
        + card("https://BOOKS.TOSCRAPE.COM:443/catalogue/book-one_1/index.html#summary")
        + card("https://example.org/catalogue/external_4/index.html")
        + card("catalogue/category/books/travel_2/index.html")
        + card("media/cover.jpg")
        + card("catalogue/invalid slug_3/index.html")
        + next_link("catalogue/page-2.html")
        + next_link("https://example.org/catalogue/page-3.html")
    )
    second_page = response(card("book-two_2/index.html?edition=first&amp;lang=en#details"))
    session = Mock()
    session.get.side_effect = [first_page, second_page]

    report = crawler.crawl(session, tmp_path, timeout=7, delay=2)

    assert report == crawler.CrawlReport(pages_saved=2, books_found=2, duplicates=1)
    assert session.get.call_args_list == [
        call(HOME, timeout=7, allow_redirects=False),
        call(PAGE_TWO, timeout=7, allow_redirects=False),
    ]
    pause.assert_called_once_with(2)
    with (tmp_path / "urls.csv").open(newline="", encoding="utf-8") as manifest:
        reader = csv.DictReader(manifest)
        assert reader.fieldnames == ["doc_id", "source_url", "catalogue_url", "discovered_at"]
        rows = list(reader)
    assert [row["source_url"] for row in rows] == [BOOK_ONE, BOOK_TWO]
    assert [row["catalogue_url"] for row in rows] == [HOME, PAGE_TWO]
    for url, page, row in zip((HOME, PAGE_TWO), (first_page, second_page), rows, strict=True):
        assert row["doc_id"] == sha256(row["source_url"].encode()).hexdigest()
        assert datetime.fromisoformat(row["discovered_at"]).utcoffset() == timedelta(0)
        capture = tmp_path / "catalogue" / f"{sha256(url.encode()).hexdigest()}.html"
        assert capture.read_bytes() == page.content


def test_pagination_cycle_stops(tmp_path):
    session = Mock()
    session.get.side_effect = [
        response(card("catalogue/book-one_1/index.html") + next_link("catalogue/page-2.html")),
        response(card("book-one_1/index.html#again") + next_link("../index.html#top")),
    ]

    report = crawler.crawl(session, tmp_path)

    assert report == crawler.CrawlReport(pages_saved=2, books_found=1, duplicates=1)
    assert session.get.call_count == 2


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (response("", 503), "HTTP 503"),
        (response("", 302), "HTTP 302"),
        (response("{}", content_type="application/json"), "tipo de contenido"),
        (response("<h1>HTML inesperado</h1>"), "enlaces válidos"),
        (Timeout("agotado"), "agotado"),
    ],
)
def test_failure_preserves_previous_manifest(tmp_path, failure, message):
    manifest = tmp_path / "urls.csv"
    manifest.write_text("manifiesto anterior", encoding="utf-8")
    session = Mock()
    session.get.side_effect = [
        response(card("catalogue/book-one_1/index.html") + next_link("catalogue/page-2.html")),
        failure,
    ]

    report = crawler.crawl(session, tmp_path)

    assert report.error is not None
    assert PAGE_TWO in report.error
    assert message in report.error
    assert report.books_found == 1
    assert manifest.read_text(encoding="utf-8") == "manifiesto anterior"


def test_rejects_insufficient_delay(tmp_path):
    session = Mock()

    with pytest.raises(ValueError, match="al menos un segundo"):
        crawler.crawl(session, tmp_path, delay=0)

    session.get.assert_not_called()
