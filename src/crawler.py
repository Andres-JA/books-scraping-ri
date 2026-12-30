"""Descubre fichas mediante enlaces del catálogo general de Books to Scrape."""

import argparse
import csv
import re
import sys
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import sleep
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup
from requests import Session

HOST = "books.toscrape.com"
START_URL = f"https://{HOST}/"
EXPECTED_BOOKS = 1000
CATALOGUE_PATH = re.compile(r"/(?:catalogue/page-[1-9][0-9]*\.html)?")
BOOK_PATH = re.compile(r"/catalogue/[a-zA-Z0-9_-]+_[0-9]+/index\.html")
BOOK_SELECTOR = "article.product_pod h3 a[href]"
NEXT_SELECTOR = "li.next a[href]"
MANIFEST_FIELDS = ("doc_id", "source_url", "catalogue_url", "discovered_at")


@dataclass
class CrawlReport:
    pages_saved: int = 0
    books_found: int = 0
    duplicates: int = 0
    error: str | None = None


def resolve_link(page_url: str, href: str, allowed_path: re.Pattern[str]) -> str | None:
    try:
        url = urlsplit(urljoin(page_url, href.strip()))
    except ValueError:
        return None

    if url.scheme != "https" or url.netloc.lower() not in (HOST, f"{HOST}:443"):
        return None

    path = "/" if url.path in ("", "/index.html") else url.path
    if not allowed_path.fullmatch(path):
        return None

    return urlunsplit(("https", HOST, path, url.query, ""))


def url_id(url: str) -> str:
    return sha256(url.encode("utf-8")).hexdigest()


def fetch_html(session: Session, url: str, timeout: float) -> bytes:
    response = session.get(url, timeout=timeout, allow_redirects=False)
    if response.status_code != 200:
        details = f"HTTP {response.status_code}"
        retry_after = response.headers.get("Retry-After")
        if retry_after:
            details += f" (Retry-After: {retry_after})"
        raise ValueError(details)

    mime_type = response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
    if mime_type not in ("text/html", "application/xhtml+xml"):
        raise ValueError(f"tipo de contenido inesperado ({mime_type or 'ausente'})")

    return response.content


def write_manifest(path: Path, rows: list[dict[str, str]]) -> None:
    temporary = NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False
    )
    temporary_path = Path(temporary.name)
    try:
        with temporary:
            writer = csv.DictWriter(temporary, fieldnames=MANIFEST_FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def crawl(
    session: Session, output_dir: Path, *, delay: float = 1.0, timeout: float = 15.0
) -> CrawlReport:
    if not isfinite(delay) or delay < 1:
        raise ValueError("la pausa debe ser de al menos un segundo")
    if not isfinite(timeout) or timeout <= 0:
        raise ValueError("el timeout debe ser positivo")

    catalogue_dir = output_dir / "catalogue"
    pending = deque([START_URL])
    visited: set[str] = set()
    books: dict[str, dict[str, str]] = {}
    report = CrawlReport()
    current = str(catalogue_dir)

    try:
        catalogue_dir.mkdir(parents=True, exist_ok=True)
        while pending:
            current = pending.popleft()
            if visited:
                sleep(delay)
            visited.add(current)

            html = fetch_html(session, current, timeout)
            (catalogue_dir / f"{url_id(current)}.html").write_bytes(html)
            report.pages_saved += 1
            page = BeautifulSoup(html, "html.parser")
            discovered_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            found_on_page = False

            for anchor in page.select(BOOK_SELECTOR):
                source_url = resolve_link(current, anchor["href"], BOOK_PATH)
                if source_url is None:
                    continue
                found_on_page = True
                if source_url in books:
                    report.duplicates += 1
                    continue
                books[source_url] = {
                    "doc_id": url_id(source_url),
                    "source_url": source_url,
                    "catalogue_url": current,
                    "discovered_at": discovered_at,
                }

            if not found_on_page:
                raise ValueError("no se encontraron enlaces válidos a fichas")

            for anchor in page.select(NEXT_SELECTOR):
                next_url = resolve_link(current, anchor["href"], CATALOGUE_PATH)
                if next_url and next_url not in visited and next_url not in pending:
                    pending.append(next_url)

        manifest = output_dir / "urls.csv"
        current = str(manifest)
        write_manifest(manifest, list(books.values()))
    except (OSError, ValueError) as exc:
        report.error = f"{current}: {exc}"

    report.books_found = len(books)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--delay", type=float, default=1.0, help="pausa entre solicitudes en segundos")
    parser.add_argument("--timeout", type=float, default=15.0, help="timeout HTTP en segundos")
    args = parser.parse_args()

    with Session() as session:
        session.headers["User-Agent"] = "books-scraping-ri/1.0 (academic catalogue crawler)"
        try:
            report = crawl(session, args.output_dir, delay=args.delay, timeout=args.timeout)
        except ValueError as exc:
            parser.error(str(exc))

    print(f"Páginas de catálogo guardadas: {report.pages_saved}")
    print(f"URLs únicas de fichas: {report.books_found}")
    print(f"Duplicados descartados: {report.duplicates}")
    print(f"Errores: {int(report.error is not None)}")
    if report.error:
        print(report.error, file=sys.stderr)
        return 1
    if report.books_found != EXPECTED_BOOKS:
        print(f"El catálogo de referencia anuncia {EXPECTED_BOOKS} fichas. Revisen la diferencia.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
