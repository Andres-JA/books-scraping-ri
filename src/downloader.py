"""Descarga secuencial de fichas HTML a partir del manifiesto generado por M1."""

import argparse
import csv
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic, sleep
from urllib.parse import urlsplit

from requests import Session
from requests.exceptions import ConnectionError as RequestsConnectionError
from requests.exceptions import RequestException, Timeout

HOST = "books.toscrape.com"
ALLOWED_CONTENT_TYPES = ("text/html", "application/xhtml+xml")
LOG_FIELDS = (
    "doc_id",
    "source_url",
    "final_url",
    "status",
    "http_status",
    "fetched_at",
    "elapsed_ms",
    "bytes",
    "html_path",
    "sha256",
    "error",
)


@dataclass
class DownloadReport:
    total: int = 0
    downloaded: int = 0
    skipped: int = 0
    failed: int = 0
    stopped_rate_limit: bool = False

    @property
    def acquired(self) -> int:
        return self.downloaded + self.skipped

    @property
    def coverage(self) -> float:
        return self.acquired / self.total if self.total else 0.0


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def is_allowed_url(url: str) -> bool:
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return False
    return parts.scheme == "https" and parts.netloc.lower() in (HOST, f"{HOST}:443")


def parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    cleaned = value.strip()
    try:
        seconds = float(cleaned)
        return max(0.0, seconds) if isfinite(seconds) else None
    except ValueError:
        pass
    try:
        target = parsedate_to_datetime(cleaned)
    except (TypeError, ValueError):
        return None
    if target.tzinfo is None:
        target = target.replace(tzinfo=timezone.utc)
    delta = (target - datetime.now(timezone.utc)).total_seconds()
    return max(0.0, delta)


def write_bytes_atomic(path: Path, data: bytes) -> None:
    temporary = NamedTemporaryFile(mode="wb", dir=path.parent, delete=False)
    temporary_path = Path(temporary.name)
    try:
        with temporary:
            temporary.write(data)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def write_log(path: Path, rows: list[dict[str, str]]) -> None:
    temporary = NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False
    )
    temporary_path = Path(temporary.name)
    try:
        with temporary:
            writer = csv.DictWriter(temporary, fieldnames=LOG_FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def read_manifest(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or not {"doc_id", "source_url"}.issubset(reader.fieldnames):
            raise ValueError("el manifiesto debe incluir las columnas doc_id y source_url")
        seen: set[str] = set()
        entries: list[dict[str, str]] = []
        for row in reader:
            doc_id = (row.get("doc_id") or "").strip()
            source_url = (row.get("source_url") or "").strip()
            if not doc_id or not source_url:
                raise ValueError("el manifiesto contiene filas sin doc_id o source_url")
            if doc_id in seen:
                continue
            seen.add(doc_id)
            entries.append({"doc_id": doc_id, "source_url": source_url})
    return entries


def load_existing_log(path: Path) -> dict[str, dict[str, str]]:
    if not path.is_file():
        return {}
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or not set(LOG_FIELDS).issubset(reader.fieldnames):
            return {}
        return {
            row["doc_id"]: {field: row.get(field, "") for field in LOG_FIELDS}
            for row in reader
            if row.get("doc_id")
        }


def has_valid_cached_file(book_path: Path, row: dict[str, str] | None) -> bool:
    if not row or row.get("status") != "ok" or not row.get("sha256"):
        return False
    if not book_path.is_file():
        return False
    try:
        digest = sha256(book_path.read_bytes()).hexdigest()
    except OSError:
        return False
    return digest == row["sha256"]


def make_log_row(
    *,
    doc_id: str,
    source_url: str,
    final_url: str = "",
    status: str,
    http_status: str = "",
    elapsed_ms: int = 0,
    size_bytes: str = "",
    html_path: str = "",
    digest: str = "",
    error: str = "",
) -> dict[str, str]:
    return {
        "doc_id": doc_id,
        "source_url": source_url,
        "final_url": final_url,
        "status": status,
        "http_status": http_status,
        "fetched_at": utc_now_iso(),
        "elapsed_ms": str(max(0, elapsed_ms)),
        "bytes": size_bytes,
        "html_path": html_path,
        "sha256": digest,
        "error": error,
    }


def fetch_one(
    session: Session,
    *,
    doc_id: str,
    source_url: str,
    book_path: Path,
    delay: float,
    timeout: float,
    max_retries: int,
    max_retry_after: float,
) -> tuple[dict[str, str], bool]:
    if not is_allowed_url(source_url):
        return (
            make_log_row(
                doc_id=doc_id,
                source_url=source_url,
                status="error",
                error="URL fuera del alcance permitido",
            ),
            False,
        )

    started = monotonic()
    last_error = ""
    last_http_status = ""
    last_final_url = ""

    for attempt in range(max_retries + 1):
        retry_after: float | None = None
        should_retry = False
        rate_limited = False

        try:
            response = session.get(source_url, timeout=timeout, allow_redirects=False)
        except (Timeout, RequestsConnectionError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            last_http_status = ""
            last_final_url = ""
            should_retry = True
        except RequestException as exc:
            elapsed_ms = int((monotonic() - started) * 1000)
            return (
                make_log_row(
                    doc_id=doc_id,
                    source_url=source_url,
                    status="error",
                    elapsed_ms=elapsed_ms,
                    error=f"{type(exc).__name__}: {exc}",
                ),
                False,
            )
        else:
            status_code = response.status_code
            last_http_status = str(status_code)
            last_final_url = getattr(response, "url", None) or source_url
            if status_code == 200:
                mime_type = (
                    response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
                )
                if mime_type not in ALLOWED_CONTENT_TYPES:
                    elapsed_ms = int((monotonic() - started) * 1000)
                    return (
                        make_log_row(
                            doc_id=doc_id,
                            source_url=source_url,
                            final_url=last_final_url,
                            status="error",
                            http_status=last_http_status,
                            elapsed_ms=elapsed_ms,
                            error=f"tipo de contenido inesperado ({mime_type or 'ausente'})",
                        ),
                        False,
                    )

                content = response.content
                try:
                    write_bytes_atomic(book_path, content)
                except OSError as exc:
                    elapsed_ms = int((monotonic() - started) * 1000)
                    return (
                        make_log_row(
                            doc_id=doc_id,
                            source_url=source_url,
                            final_url=last_final_url,
                            status="error",
                            http_status=last_http_status,
                            elapsed_ms=elapsed_ms,
                            error=f"error de escritura: {exc}",
                        ),
                        False,
                    )

                elapsed_ms = int((monotonic() - started) * 1000)
                return (
                    make_log_row(
                        doc_id=doc_id,
                        source_url=source_url,
                        final_url=last_final_url,
                        status="ok",
                        http_status=last_http_status,
                        elapsed_ms=elapsed_ms,
                        size_bytes=str(len(content)),
                        html_path=f"books/{doc_id}.html",
                        digest=sha256(content).hexdigest(),
                    ),
                    False,
                )

            retry_after = parse_retry_after(response.headers.get("Retry-After"))
            last_error = f"HTTP {status_code}"
            if retry_after is not None:
                last_error += f" (Retry-After: {retry_after:g}s)"

            if status_code == 429:
                rate_limited = True
                should_retry = True
                if retry_after is not None and retry_after > max_retry_after:
                    elapsed_ms = int((monotonic() - started) * 1000)
                    return (
                        make_log_row(
                            doc_id=doc_id,
                            source_url=source_url,
                            final_url=last_final_url,
                            status="error",
                            http_status=last_http_status,
                            elapsed_ms=elapsed_ms,
                            error=f"{last_error}; supera espera máxima",
                        ),
                        True,
                    )
            elif 500 <= status_code < 600:
                should_retry = True

        if should_retry and attempt < max_retries:
            wait_seconds = max(delay * (2**attempt), retry_after or 0.0)
            if wait_seconds > max_retry_after:
                elapsed_ms = int((monotonic() - started) * 1000)
                return (
                    make_log_row(
                        doc_id=doc_id,
                        source_url=source_url,
                        final_url=last_final_url,
                        status="error",
                        http_status=last_http_status,
                        elapsed_ms=elapsed_ms,
                        error=f"{last_error}; espera requerida supera el límite",
                    ),
                    rate_limited,
                )
            sleep(wait_seconds)
            continue

        elapsed_ms = int((monotonic() - started) * 1000)
        return (
            make_log_row(
                doc_id=doc_id,
                source_url=source_url,
                final_url=last_final_url,
                status="error",
                http_status=last_http_status,
                elapsed_ms=elapsed_ms,
                error=last_error,
            ),
            rate_limited,
        )

    elapsed_ms = int((monotonic() - started) * 1000)
    return (
        make_log_row(
            doc_id=doc_id,
            source_url=source_url,
            final_url=last_final_url,
            status="error",
            http_status=last_http_status,
            elapsed_ms=elapsed_ms,
            error=last_error,
        ),
        False,
    )


def download_all(
    session: Session,
    manifest_path: Path,
    output_dir: Path,
    *,
    delay: float = 1.0,
    timeout: float = 15.0,
    max_retries: int = 3,
    max_retry_after: float = 60.0,
    force: bool = False,
) -> DownloadReport:
    if not isfinite(delay) or delay < 1:
        raise ValueError("la pausa debe ser de al menos un segundo")
    if not isfinite(timeout) or timeout <= 0:
        raise ValueError("el timeout debe ser positivo")
    if max_retries < 0:
        raise ValueError("max_retries no puede ser negativo")
    if not isfinite(max_retry_after) or max_retry_after <= 0:
        raise ValueError("max_retry_after debe ser positivo")

    entries = read_manifest(manifest_path)
    books_dir = output_dir / "books"
    books_dir.mkdir(parents=True, exist_ok=True)
    log_path = output_dir / "crawl_log.csv"
    log_map = load_existing_log(log_path)

    report = DownloadReport(total=len(entries))
    made_request = False

    for entry in entries:
        doc_id = entry["doc_id"]
        source_url = entry["source_url"]
        book_path = books_dir / f"{doc_id}.html"

        if not force and has_valid_cached_file(book_path, log_map.get(doc_id)):
            report.skipped += 1
            continue

        if made_request:
            sleep(delay)
        made_request = True

        row, stop_now = fetch_one(
            session,
            doc_id=doc_id,
            source_url=source_url,
            book_path=book_path,
            delay=delay,
            timeout=timeout,
            max_retries=max_retries,
            max_retry_after=max_retry_after,
        )
        log_map[doc_id] = row
        write_log(log_path, [log_map[item["doc_id"]] for item in entries if item["doc_id"] in log_map])

        if row["status"] == "ok":
            report.downloaded += 1
        else:
            report.failed += 1

        if stop_now:
            report.stopped_rate_limit = True
            break

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("data/raw/urls.csv"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--delay", type=float, default=1.0, help="pausa entre solicitudes en segundos")
    parser.add_argument("--timeout", type=float, default=15.0, help="timeout HTTP en segundos")
    parser.add_argument("--max-retries", type=int, default=3, help="reintentos por errores transitorios")
    parser.add_argument(
        "--max-retry-after",
        type=float,
        default=60.0,
        help="espera máxima permitida ante Retry-After en segundos",
    )
    parser.add_argument("--force", action="store_true", help="descarga nuevamente fichas ya guardadas")
    args = parser.parse_args()

    with Session() as session:
        session.headers["User-Agent"] = "books-scraping-ri/1.0 (academic downloader)"
        try:
            report = download_all(
                session,
                args.manifest,
                args.output_dir,
                delay=args.delay,
                timeout=args.timeout,
                max_retries=args.max_retries,
                max_retry_after=args.max_retry_after,
                force=args.force,
            )
        except (OSError, ValueError) as exc:
            parser.error(str(exc))

    print(f"URLs únicas en manifiesto: {report.total}")
    print(f"Fichas descargadas: {report.downloaded}")
    print(f"Fichas reutilizadas: {report.skipped}")
    print(f"Errores: {report.failed}")
    print(f"Cobertura: {report.acquired}/{report.total} ({report.coverage * 100:.2f}%)")
    if report.stopped_rate_limit:
        print("Ejecución detenida por limitación del servidor (HTTP 429 / Retry-After).", file=sys.stderr)
        return 1
    return 0 if report.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
