"""Pruebas unitarias con mocks para M2 (downloader)."""

import csv
import sys
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from requests.exceptions import Timeout

from src import downloader

BOOK_ONE_URL = "https://books.toscrape.com/catalogue/book-one_1/index.html"
BOOK_TWO_URL = "https://books.toscrape.com/catalogue/book-two_2/index.html"
BOOK_ONE_ID = sha256(BOOK_ONE_URL.encode("utf-8")).hexdigest()
BOOK_TWO_ID = sha256(BOOK_TWO_URL.encode("utf-8")).hexdigest()


def write_manifest(path: Path, rows: list[tuple[str, str]]) -> Path:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=("doc_id", "source_url", "catalogue_url", "discovered_at")
        )
        writer.writeheader()
        for doc_id, source_url in rows:
            writer.writerow(
                {
                    "doc_id": doc_id,
                    "source_url": source_url,
                    "catalogue_url": "https://books.toscrape.com/",
                    "discovered_at": "2026-12-30T00:00:00+00:00",
                }
            )
    return path


def make_response(
    body: bytes = b"<html><body><h1>Libro</h1></body></html>",
    status: int = 200,
    content_type: str = "text/html; charset=utf-8",
    url: str = BOOK_ONE_URL,
    extra_headers: dict[str, str] | None = None,
) -> SimpleNamespace:
    headers = {"Content-Type": content_type}
    if extra_headers:
        headers.update(extra_headers)
    return SimpleNamespace(content=body, status_code=status, headers=headers, url=url)


def read_log(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == list(downloader.LOG_FIELDS)
        return list(reader)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> Mock:
    mock_sleep = Mock()
    monkeypatch.setattr(downloader, "sleep", mock_sleep)
    return mock_sleep


def test_downloads_valid_html_and_writes_log(tmp_path: Path, no_sleep: Mock) -> None:
    manifest = write_manifest(
        tmp_path / "urls.csv",
        [(BOOK_ONE_ID, BOOK_ONE_URL), (BOOK_TWO_ID, BOOK_TWO_URL)],
    )
    body_one = "<html><body><h1>Café £12.50</h1></body></html>".encode("utf-8")
    body_two = b"<html><body><h1>Segundo</h1></body></html>"
    session = Mock()
    session.get.side_effect = [
        make_response(body_one, url=BOOK_ONE_URL),
        make_response(body_two, url=BOOK_TWO_URL),
    ]

    report = downloader.download_all(session, manifest, tmp_path / "out", delay=1.5, timeout=9)

    assert report == downloader.DownloadReport(total=2, downloaded=2, skipped=0, failed=0)
    assert report.coverage == 1.0
    assert session.get.call_args_list == [
        call(BOOK_ONE_URL, timeout=9, allow_redirects=False),
        call(BOOK_TWO_URL, timeout=9, allow_redirects=False),
    ]
    no_sleep.assert_called_once_with(1.5)

    rows = read_log(tmp_path / "out" / "crawl_log.csv")
    assert len(rows) == 2
    for row, doc_id, source_url, body in zip(
        rows,
        (BOOK_ONE_ID, BOOK_TWO_ID),
        (BOOK_ONE_URL, BOOK_TWO_URL),
        (body_one, body_two),
        strict=True,
    ):
        assert row["doc_id"] == doc_id
        assert row["source_url"] == source_url
        assert row["final_url"] == source_url
        assert row["status"] == "ok"
        assert row["http_status"] == "200"
        assert row["bytes"] == str(len(body))
        assert row["html_path"] == f"books/{doc_id}.html"
        assert row["sha256"] == sha256(body).hexdigest()
        assert row["error"] == ""
        assert datetime.fromisoformat(row["fetched_at"]).utcoffset() == timedelta(0)
        assert int(row["elapsed_ms"]) >= 0
        assert (tmp_path / "out" / row["html_path"]).read_bytes() == body


def test_timeout_retries_with_backoff_and_logs_failure(tmp_path: Path, no_sleep: Mock) -> None:
    manifest = write_manifest(tmp_path / "urls.csv", [(BOOK_ONE_ID, BOOK_ONE_URL)])
    session = Mock()
    session.get.side_effect = Timeout("tiempo agotado")

    report = downloader.download_all(session, manifest, tmp_path / "out", delay=1.0, max_retries=2)

    assert report == downloader.DownloadReport(total=1, downloaded=0, skipped=0, failed=1)
    assert session.get.call_count == 3
    assert no_sleep.call_args_list == [call(1.0), call(2.0)]
    assert not (tmp_path / "out" / "books" / f"{BOOK_ONE_ID}.html").exists()
    rows = read_log(tmp_path / "out" / "crawl_log.csv")
    assert rows[0]["status"] == "error"
    assert rows[0]["http_status"] == ""
    assert "Timeout" in rows[0]["error"]


def test_http_404_does_not_retry_or_save_html(tmp_path: Path, no_sleep: Mock) -> None:
    manifest = write_manifest(tmp_path / "urls.csv", [(BOOK_ONE_ID, BOOK_ONE_URL)])
    session = Mock()
    session.get.return_value = make_response(b"<h1>Not Found</h1>", status=404)

    report = downloader.download_all(session, manifest, tmp_path / "out", max_retries=3)

    assert report.failed == 1
    assert session.get.call_count == 1
    no_sleep.assert_not_called()
    assert not (tmp_path / "out" / "books" / f"{BOOK_ONE_ID}.html").exists()
    rows = read_log(tmp_path / "out" / "crawl_log.csv")
    assert rows[0]["status"] == "error"
    assert rows[0]["http_status"] == "404"
    assert rows[0]["sha256"] == ""


def test_http_429_respects_retry_after_and_recovers(tmp_path: Path, no_sleep: Mock) -> None:
    manifest = write_manifest(tmp_path / "urls.csv", [(BOOK_ONE_ID, BOOK_ONE_URL)])
    session = Mock()
    session.get.side_effect = [
        make_response(b"", status=429, extra_headers={"Retry-After": "5"}),
        make_response(b"<html>ok</html>", status=200),
    ]

    report = downloader.download_all(
        session, manifest, tmp_path / "out", delay=1.0, max_retries=2, max_retry_after=10.0
    )

    assert report.downloaded == 1
    assert report.stopped_rate_limit is False
    no_sleep.assert_called_once_with(5.0)
    assert (tmp_path / "out" / "books" / f"{BOOK_ONE_ID}.html").read_bytes() == b"<html>ok</html>"


def test_http_429_stops_run_when_retry_after_exceeds_limit(tmp_path: Path, no_sleep: Mock) -> None:
    manifest = write_manifest(
        tmp_path / "urls.csv",
        [(BOOK_ONE_ID, BOOK_ONE_URL), (BOOK_TWO_ID, BOOK_TWO_URL)],
    )
    session = Mock()
    session.get.return_value = make_response(
        b"", status=429, extra_headers={"Retry-After": "120"}
    )

    report = downloader.download_all(
        session, manifest, tmp_path / "out", delay=1.0, max_retries=2, max_retry_after=30.0
    )

    assert report.failed == 1
    assert report.downloaded == 0
    assert report.stopped_rate_limit is True
    assert session.get.call_count == 1
    no_sleep.assert_not_called()
    rows = read_log(tmp_path / "out" / "crawl_log.csv")
    assert len(rows) == 1
    assert rows[0]["http_status"] == "429"
    assert "supera espera máxima" in rows[0]["error"]


@pytest.mark.parametrize(("retry_after", "expected_wait"), [(None, 1.0), ("5", 5.0)])
def test_http_503_retries_and_succeeds(
    tmp_path: Path, no_sleep: Mock, retry_after: str | None, expected_wait: float
) -> None:
    manifest = write_manifest(tmp_path / "urls.csv", [(BOOK_ONE_ID, BOOK_ONE_URL)])
    session = Mock()
    headers = {"Retry-After": retry_after} if retry_after is not None else None
    session.get.side_effect = [
        make_response(b"", status=503, extra_headers=headers),
        make_response(b"<html>recuperado</html>", status=200),
    ]

    report = downloader.download_all(session, manifest, tmp_path / "out", delay=1.0, max_retries=2)

    assert report.downloaded == 1
    assert report.stopped_rate_limit is False
    assert session.get.call_count == 2
    no_sleep.assert_called_once_with(expected_wait)


def test_non_html_content_is_rejected_without_saving(tmp_path: Path) -> None:
    manifest = write_manifest(tmp_path / "urls.csv", [(BOOK_ONE_ID, BOOK_ONE_URL)])
    session = Mock()
    session.get.return_value = make_response(b'{"ok": false}', content_type="application/json")

    report = downloader.download_all(session, manifest, tmp_path / "out")

    assert report.failed == 1
    assert session.get.call_count == 1
    assert not (tmp_path / "out" / "books" / f"{BOOK_ONE_ID}.html").exists()
    rows = read_log(tmp_path / "out" / "crawl_log.csv")
    assert "tipo de contenido inesperado" in rows[0]["error"]


def test_resumes_valid_cache_and_redownloads_altered_file(tmp_path: Path) -> None:
    manifest = write_manifest(
        tmp_path / "urls.csv",
        [(BOOK_ONE_ID, BOOK_ONE_URL), (BOOK_TWO_ID, BOOK_TWO_URL)],
    )
    out_dir = tmp_path / "out"
    first_session = Mock()
    first_session.get.side_effect = [
        make_response(b"<html>uno</html>", url=BOOK_ONE_URL),
        make_response(b"<html>dos</html>", url=BOOK_TWO_URL),
    ]
    assert downloader.download_all(first_session, manifest, out_dir).downloaded == 2

    (out_dir / "books" / f"{BOOK_TWO_ID}.html").write_bytes(b"corrupto")

    second_session = Mock()
    second_session.get.return_value = make_response(b"<html>dos-nuevo</html>", url=BOOK_TWO_URL)
    report = downloader.download_all(second_session, manifest, out_dir)

    assert report == downloader.DownloadReport(total=2, downloaded=1, skipped=1, failed=0)
    assert [c.args[0] for c in second_session.get.call_args_list] == [BOOK_TWO_URL]
    assert (out_dir / "books" / f"{BOOK_TWO_ID}.html").read_bytes() == b"<html>dos-nuevo</html>"

    force_session = Mock()
    force_session.get.side_effect = [
        make_response(b"<html>uno-f</html>", url=BOOK_ONE_URL),
        make_response(b"<html>dos-f</html>", url=BOOK_TWO_URL),
    ]
    forced = downloader.download_all(force_session, manifest, out_dir, force=True)
    assert forced.downloaded == 2
    assert forced.skipped == 0


def test_write_failure_logs_error_and_leaves_no_ok_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = write_manifest(tmp_path / "urls.csv", [(BOOK_ONE_ID, BOOK_ONE_URL)])
    session = Mock()
    session.get.return_value = make_response(b"<html>ok</html>")

    def boom(path: Path, data: bytes) -> None:
        raise OSError("disco lleno")

    monkeypatch.setattr(downloader, "write_bytes_atomic", boom)

    report = downloader.download_all(session, manifest, tmp_path / "out")

    assert report.failed == 1
    assert report.downloaded == 0
    rows = read_log(tmp_path / "out" / "crawl_log.csv")
    assert rows[0]["status"] == "error"
    assert rows[0]["http_status"] == "200"
    assert rows[0]["sha256"] == ""
    assert "disco lleno" in rows[0]["error"]


def test_rejects_invalid_url_and_bad_parameters(tmp_path: Path) -> None:
    bad_url = "https://example.org/book/1"
    bad_id = sha256(bad_url.encode("utf-8")).hexdigest()
    manifest = write_manifest(tmp_path / "urls.csv", [(bad_id, bad_url)])
    session = Mock()

    report = downloader.download_all(session, manifest, tmp_path / "out")
    assert report.failed == 1
    session.get.assert_not_called()

    tampered = write_manifest(tmp_path / "tampered.csv", [("../escape", BOOK_ONE_URL)])
    tampered_out = tmp_path / "tampered-out"
    with pytest.raises(ValueError, match="SHA-256"):
        downloader.download_all(session, tampered, tampered_out)
    session.get.assert_not_called()
    assert not tampered_out.exists()

    with pytest.raises(ValueError, match="al menos un segundo"):
        downloader.download_all(session, manifest, tmp_path / "out", delay=0.5)
    with pytest.raises(ValueError, match="timeout"):
        downloader.download_all(session, manifest, tmp_path / "out", timeout=0)
    with pytest.raises(ValueError, match="max_retries"):
        downloader.download_all(session, manifest, tmp_path / "out", max_retries=-1)


def test_http_503_retry_after_stops_even_without_retries(tmp_path: Path, no_sleep: Mock) -> None:
    manifest = write_manifest(
        tmp_path / "urls.csv",
        [(BOOK_ONE_ID, BOOK_ONE_URL), (BOOK_TWO_ID, BOOK_TWO_URL)],
    )
    session = Mock()
    session.get.return_value = make_response(
        b"", status=503, extra_headers={"Retry-After": "120"}
    )

    report = downloader.download_all(
        session, manifest, tmp_path / "out", max_retries=0, max_retry_after=30.0
    )

    assert report.stopped_rate_limit is True
    assert report.failed == 1
    assert session.get.call_count == 1
    no_sleep.assert_not_called()


@pytest.mark.parametrize(
    ("delay", "max_retries", "max_retry_after", "expected_waits"),
    [(1.0, 0, 30.0, ()), (1.0, 1, 30.0, (5.0,)), (4.0, 2, 6.0, (5.0,))],
    ids=["retries-disabled", "retries-exhausted", "backoff-exceeds-limit"],
)
def test_http_503_retry_after_stops_when_no_retry_is_scheduled(
    tmp_path: Path,
    no_sleep: Mock,
    delay: float,
    max_retries: int,
    max_retry_after: float,
    expected_waits: tuple[float, ...],
) -> None:
    manifest = write_manifest(
        tmp_path / "urls.csv",
        [(BOOK_ONE_ID, BOOK_ONE_URL), (BOOK_TWO_ID, BOOK_TWO_URL)],
    )
    session = Mock()
    session.get.return_value = make_response(b"", status=503, extra_headers={"Retry-After": "5"})
    out_dir = tmp_path / "out"

    report = downloader.download_all(
        session, manifest, out_dir,
        delay=delay, max_retries=max_retries, max_retry_after=max_retry_after,
    )

    assert report == downloader.DownloadReport(total=2, failed=1, stopped_rate_limit=True)
    assert [request.args[0] for request in session.get.call_args_list] == (
        [BOOK_ONE_URL] * (len(expected_waits) + 1)
    )
    assert no_sleep.call_args_list == [call(seconds) for seconds in expected_waits]
    rows = read_log(out_dir / "crawl_log.csv")
    assert [(row["doc_id"], row["status"], row["http_status"]) for row in rows] == [
        (BOOK_ONE_ID, "error", "503"),
    ]
    assert "Retry-After: 5s" in rows[0]["error"]


@pytest.mark.parametrize("force", [False, True])
def test_rate_limit_preserves_coverage_of_later_cached_books(
    tmp_path: Path, no_sleep: Mock, force: bool
) -> None:
    manifest = write_manifest(
        tmp_path / "urls.csv",
        [(BOOK_ONE_ID, BOOK_ONE_URL), (BOOK_TWO_ID, BOOK_TWO_URL)],
    )
    out_dir = tmp_path / "out"
    cached_html = b"<html>Libro guardado</html>"
    first_session = Mock()
    first_session.get.side_effect = [
        make_response(status=404),
        make_response(cached_html, url=BOOK_TWO_URL),
    ]
    assert downloader.download_all(first_session, manifest, out_dir).coverage == 0.5
    no_sleep.reset_mock()

    second_session = Mock()
    second_session.get.return_value = make_response(status=503, extra_headers={"Retry-After": "120"})

    report = downloader.download_all(second_session, manifest, out_dir, force=force)

    assert report == downloader.DownloadReport(
        total=2, skipped=1, failed=1, stopped_rate_limit=True
    )
    assert report.coverage == 0.5
    second_session.get.assert_called_once_with(BOOK_ONE_URL, timeout=15.0, allow_redirects=False)
    no_sleep.assert_not_called()
    rows = read_log(out_dir / "crawl_log.csv")
    assert [(row["status"], row["http_status"]) for row in rows] == [("error", "503"), ("ok", "200")]
    assert (out_dir / rows[1]["html_path"]).read_bytes() == cached_html


def test_parse_retry_after_formats() -> None:
    assert downloader.parse_retry_after("12") == 12.0
    assert downloader.parse_retry_after("invalido") is None
    assert downloader.parse_retry_after(None) is None
    future = datetime.now(timezone.utc) + timedelta(seconds=20)
    parsed = downloader.parse_retry_after(format_datetime(future, usegmt=True))
    assert parsed is not None and 10.0 <= parsed <= 25.0


def test_main_cli_exit_codes_and_coverage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    manifest = write_manifest(tmp_path / "urls.csv", [(BOOK_ONE_ID, BOOK_ONE_URL)])

    def make_ctx(resp: SimpleNamespace) -> Mock:
        session = Mock()
        session.headers = {}
        session.get.return_value = resp
        ctx = Mock()
        ctx.__enter__ = Mock(return_value=session)
        ctx.__exit__ = Mock(return_value=False)
        return ctx

    monkeypatch.setattr(downloader, "Session", Mock(return_value=make_ctx(make_response())))
    monkeypatch.setattr(
        sys,
        "argv",
        ["downloader", "--manifest", str(manifest), "--output-dir", str(tmp_path / "ok")],
    )
    assert downloader.main() == 0
    assert "Cobertura: 1/1 (100.00%)" in capsys.readouterr().out

    monkeypatch.setattr(
        downloader, "Session", Mock(return_value=make_ctx(make_response(b"", status=404)))
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["downloader", "--manifest", str(manifest), "--output-dir", str(tmp_path / "fail")],
    )
    assert downloader.main() == 1
    assert "Cobertura: 0/1 (0.00%)" in capsys.readouterr().out
