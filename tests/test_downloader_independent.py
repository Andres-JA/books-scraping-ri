"""Pruebas independientes de revisión de M2 (sin peticiones reales)."""

import csv
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from requests.exceptions import Timeout

from src import downloader

URLS = [f"https://books.toscrape.com/catalogue/fixture-{i}_{i}/index.html" for i in (1, 2, 3)]
IDS = [sha256(url.encode()).hexdigest() for url in URLS]
HTML = b"<!DOCTYPE html>\r\n<html><body>Caf\xc3\xa9</body></html>\r\n"


def manifest(tmp_path, count=1):
    path = tmp_path / "urls.csv"
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["doc_id", "source_url", "catalogue_url", "discovered_at"])
        writer.writerows((i, u, "https://books.toscrape.com/", "2026-12-30T00:00:00+00:00")
                         for i, u in zip(IDS[:count], URLS[:count], strict=True))
    return path


def response(status=200, body=HTML, mime="text/html", retry=None, url=URLS[0], location=None):
    headers = {"Content-Type": mime}
    if retry is not None:
        headers["Retry-After"] = retry
    if location:
        headers["Location"] = location
    return SimpleNamespace(status_code=status, content=body, headers=headers, url=url)


def rows(out):
    with (out / "crawl_log.csv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("No se permiten solicitudes HTTP reales")
    monkeypatch.setattr(downloader.Session, "request", forbidden)
    pause = Mock()
    monkeypatch.setattr(downloader, "sleep", pause)
    return pause


def test_timeout_then_valid_preserves_exact_bytes(tmp_path, offline):
    session = Mock()
    session.get.side_effect = [Timeout("simulado"), response()]
    out = tmp_path / "raw"
    report = downloader.download_all(session, manifest(tmp_path), out, max_retries=1)
    assert (report.downloaded, report.failed, report.coverage) == (1, 0, 1.0)
    assert session.get.call_count == 2
    offline.assert_called_once_with(1.0)
    row = rows(out)[0]
    assert row["doc_id"] == IDS[0] and row["http_status"] == "200"
    assert row["bytes"] == str(len(HTML))
    assert row["sha256"] == sha256(HTML).hexdigest()
    assert (out / row["html_path"]).read_bytes() == HTML


@pytest.mark.parametrize("status,mime,location", [
    (404, "text/html", None),
    (200, "application/octet-stream", None),
    (302, "text/html", "https://example.org/"),
])
def test_permanent_failure_keeps_log_without_html(tmp_path, offline, status, mime, location):
    session = Mock()
    session.get.return_value = response(status, mime=mime, location=location)
    out = tmp_path / "raw"
    report = downloader.download_all(session, manifest(tmp_path), out)
    assert report.failed == 1 and report.coverage == 0.0
    session.get.assert_called_once_with(URLS[0], timeout=15.0, allow_redirects=False)
    offline.assert_not_called()
    row = rows(out)[0]
    assert row["status"] == "error" and row["http_status"] == str(status)
    assert not row["html_path"] and not row["sha256"] and row["error"]
    assert not list((out / "books").glob("*.html"))


def test_429_persistent_stops_before_next_document(tmp_path, offline):
    session = Mock()
    session.get.return_value = response(429, retry="3")
    out = tmp_path / "raw"
    report = downloader.download_all(session, manifest(tmp_path, 2), out, max_retries=1)
    assert report.stopped_rate_limit and report.failed == 1 and report.coverage == 0.0
    assert [c.args[0] for c in session.get.call_args_list] == [URLS[0], URLS[0]]
    assert offline.call_args_list == [call(3.0)]
    assert len(rows(out)) == 1 and rows(out)[0]["http_status"] == "429"


def test_resume_missing_file_only_downloads_missing(tmp_path, offline):
    out = tmp_path / "raw"
    path = manifest(tmp_path, 2)
    first = Mock()
    first.get.side_effect = [response(), response(url=URLS[1])]
    assert downloader.download_all(first, path, out).coverage == 1.0
    (out / "books" / f"{IDS[1]}.html").unlink()
    second = Mock()
    second.get.return_value = response(url=URLS[1])
    r = downloader.download_all(second, path, out)
    assert (r.downloaded, r.skipped, r.failed, r.coverage) == (1, 1, 0, 1.0)
    second.get.assert_called_once_with(URLS[1], timeout=15.0, allow_redirects=False)
    assert len(rows(out)) == 2
    third = Mock()
    assert downloader.download_all(third, path, out).skipped == 2
    third.get.assert_not_called()


def test_atomic_replace_failure_cleans_temporary_and_logs(tmp_path, monkeypatch):
    original = Path.replace
    def fail_book_replace(self, target):
        if Path(target).suffix == ".html":
            raise OSError("fallo de reemplazo simulado")
        return original(self, target)
    monkeypatch.setattr(Path, "replace", fail_book_replace)
    out = tmp_path / "raw"
    session = Mock()
    session.get.return_value = response()
    report = downloader.download_all(session, manifest(tmp_path), out)
    assert report.failed == 1 and report.downloaded == 0
    assert not list((out / "books").iterdir())
    assert rows(out)[0]["status"] == "error"
    assert "escritura" in rows(out)[0]["error"]


def test_retry_after_503_excessive_stops_acquisition(tmp_path, offline):
    # La especificación limita Retry-After y exige detener la ejecución,
    # no enviar otra petición al mismo host por una URL distinta.
    session = Mock()
    session.get.side_effect = [response(503, retry="120"), response(url=URLS[1])]
    out = tmp_path / "raw"
    report = downloader.download_all(session, manifest(tmp_path, 2), out,
                                     max_retries=1, max_retry_after=30)
    assert session.get.call_count == 1
    assert report.stopped_rate_limit and report.failed == 1 and report.coverage == 0.0
    assert len(rows(out)) == 1 and rows(out)[0]["http_status"] == "503"
    offline.assert_not_called()
