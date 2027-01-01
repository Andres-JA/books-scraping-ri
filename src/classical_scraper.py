"""M3: deterministic extraction from the verified local M2 capture."""
from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import perf_counter
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, NavigableString, Tag

COLUMNS = (
    "doc_id", "book_id", "title", "category", "description", "price",
    "currency", "rating", "available_stock", "number_of_reviews",
    "image_url", "source_url", "scraped_at",
)
ERROR_COLUMNS = ("doc_id", "source_url", "field", "reason")
ATTRIBUTES = COLUMNS[1:11]
RATINGS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
MANIFEST_FIELDS = {"doc_id", "source_url"}
LOG_FIELDS = MANIFEST_FIELDS | {"status", "http_status", "bytes", "html_path", "sha256"}
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
PRICE = re.compile(r"(?:(£|GBP|EUR|USD|€)\s*)?([0-9]+(?:\.[0-9]+)?)\s*(GBP|EUR|USD)?\Z")


def normalize(text: str) -> str:
    return " ".join(text.split())


# Preserve actual whitespace around inline markup; only structural breaks add a space.
TEXT_BREAKS = {"br", "hr", "p", "div", "ul", "ol", "li", "blockquote", "pre",
               "section", "article", "h1", "h2", "h3", "h4", "h5", "h6",
               "table", "tr", "td", "th"}
NON_TEXT_TAGS = {"script", "style", "template", "noscript"}


def node_text(node: Tag | None) -> str:
    if node is None:
        return ""
    pieces: list[str] = []

    def visit(child) -> None:
        # Exact type: comments and other special NavigableString subclasses
        # are not visible text.
        if type(child) is NavigableString:
            pieces.append(str(child))
        elif isinstance(child, Tag) and child.name not in NON_TEXT_TAGS:
            boundary = child.name in TEXT_BREAKS
            if boundary:
                pieces.append(" ")
            for item in child.children:
                visit(item)
            if boundary:
                pieces.append(" ")

    visit(node)
    return normalize("".join(pieces))


def main_rating(root: Tag, title: Tag | None) -> int | None:
    """Restrict rating to the heading's details block, never the whole article.

    A changed product_main class can still be handled when the rating is
    adjacent to the title. Nested recommendations and conflicting values
    are not legitimate evidence of the primary book's rating.
    """
    if title is None:
        return None
    scope = title.find_parent(class_="product_main")
    if scope is None:
        scope = title.parent
    if not isinstance(scope, Tag):
        return None
    # When the heading sits directly under a page root, accept only a
    # direct sibling; don't broaden the search into secondary sections.
    stars = (scope.find_all(class_="star-rating", recursive=False)
             if scope is root or scope.name in {"body", "html"} else
             scope.select(".star-rating"))
    candidates = []
    for star in stars:
        secondary = False
        for ancestor in (star, *star.parents):
            if ancestor is scope:
                break
            classes = set(ancestor.get("class", []))
            if (ancestor.name in {"aside", "nav", "article"}
                    or classes & {"product_pod", "related", "related-products",
                                  "recommendations", "recommendation"}):
                secondary = True
                break
        if not secondary:
            candidates.append(star)
    if len(candidates) != 1:
        return None
    values = {RATINGS[c.casefold()] for c in candidates[0].get("class", [])
              if c.casefold() in RATINGS}
    return next(iter(values)) if len(values) == 1 else None


def description(root: Tag) -> str:
    marker = root.select_one("#product_description")
    if marker is None:
        marker = next((h for h in root.find_all(["h2", "h3"])
                       if node_text(h).casefold() == "product description"), None)
    if marker is None:
        return ""
    # The site wraps the heading in a sub-header div followed by paragraph(s).
    if marker.name in ("h2", "h3") and isinstance(marker.parent, Tag):
        parent = marker.parent
        if parent.name == "div" and node_text(parent) == node_text(marker):
            marker = parent
    parts = []
    for sibling in marker.find_next_siblings():
        if sibling.name == "p":
            parts.append(node_text(sibling))
        else:
            break
    return normalize(" ".join(parts))


def product_information(root: Tag) -> dict[str, str]:
    """Locate the correct table by labels rather than class or row number."""
    names = {"upc", "price (incl. tax)", "availability", "number of reviews"}
    best: dict[str, str] = {}
    for table in root.find_all("table"):
        mapping: dict[str, str] = {}
        for tr in table.find_all("tr"):
            th, td = tr.find("th"), tr.find("td")
            if th and td:
                key = node_text(th).casefold()
                # Refuse conflicting duplicate labels rather than guessing.
                val = node_text(td)
                mapping[key] = val if key not in mapping or mapping[key] == val else ""
        if len(names & mapping.keys()) > len(names & best.keys()):
            best = mapping
    return best


def parse_price(raw: str) -> tuple[Decimal | None, str | None]:
    match = PRICE.fullmatch(normalize(raw))
    if not match:
        return None, None
    prefix, amount, suffix = match.groups()
    mapping = {"£": "GBP", "€": "EUR"}
    p = mapping.get(prefix, prefix)
    if p and suffix and p != suffix:
        return None, None
    return Decimal(amount), p or suffix


def parse_stock(raw: str) -> int | None:
    raw = normalize(raw)
    match = re.fullmatch(r"In stock\s*\(\s*(\d+)\s+available\s*\)", raw, re.I)
    if match:
        return int(match[1])
    if re.fullmatch(r"out of stock(?:\s*\(\s*0\s+available\s*\))?", raw, re.I):
        return 0
    return None


def parse_count(raw: str) -> int | None:
    return int(raw) if re.fullmatch(r"[0-9]+", raw) else None


def parse_book(html: bytes, doc_id: str, source_url: str, scraped_at: str) -> tuple[dict, list[dict]]:
    soup = BeautifulSoup(html, "html.parser", from_encoding="utf-8")
    root = soup.select_one("article.product_page") or soup.select_one("#content_inner") or soup
    info = product_information(root)
    errors: list[dict] = []
    values = dict.fromkeys(COLUMNS)
    values.update(doc_id=doc_id, source_url=source_url, scraped_at=scraped_at)

    def put(field: str, value, reason: str = "ausente o inválido") -> None:
        if value is None or value == "":
            errors.append(dict(doc_id=doc_id, source_url=source_url, field=field, reason=reason))
        else:
            values[field] = value

    put("book_id", info.get("upc"), "UPC ausente o contradictorio")
    title = root.select_one(".product_main h1") or root.find("h1")
    put("title", node_text(title))
    items = soup.select(".breadcrumb li")
    # Home > Books > specific category > title. Refuse generic categories.
    category = node_text(items[-2]) if len(items) >= 4 else ""
    if category.casefold() in {"home", "books"}:
        category = ""
    put("category", category)
    put("description", description(root), "descripción ausente")
    price, currency = parse_price(info.get("price (incl. tax)", ""))
    put("price", price, "precio con impuestos ausente o inválido")
    put("currency", currency, "moneda no identificada explícitamente")
    put("rating", main_rating(root, title), "valoración ausente, inválida o ambigua en la ficha")
    put("available_stock", parse_stock(info.get("availability", "")),
        "cantidad de stock no explícita o inválida")
    put("number_of_reviews", parse_count(info.get("number of reviews", "")))
    cover = root.select_one("#product_gallery img[src]") or root.select_one(".carousel-inner img[src]")
    image = None
    if cover and normalize(cover.get("src", "")):
        try:
            candidate = urljoin(source_url, cover["src"].strip())
            parts = urlsplit(candidate)
            if parts.scheme in {"https", "http"} and parts.netloc:
                image = candidate
        except ValueError:
            pass
    put("image_url", image)
    return values, errors


def read_index(path: Path, required: set[str]) -> dict[str, dict[str, str]]:
    result = {}
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or not required <= set(reader.fieldnames):
            raise ValueError(f"{path}: faltan columnas {required - set(reader.fieldnames or [])}")
        for row in reader:
            doc_id, url = row["doc_id"], row["source_url"]
            if not doc_id or not url or not HEX64.fullmatch(doc_id):
                raise ValueError(f"{path}: identificador/URL inválido")
            if sha256(url.encode("utf-8")).hexdigest() != doc_id:
                raise ValueError(f"{path}: doc_id no coincide con SHA-256 de source_url: {doc_id}")
            if doc_id in result:
                raise ValueError(f"{path}: doc_id duplicado: {doc_id}")
            result[doc_id] = row
    return result


def verified_html(raw_dir: Path, doc_id: str, entry: dict | None) -> bytes:
    if entry is None:
        raise ValueError("documento ausente del registro de adquisición")
    if entry["status"] != "ok" or entry["http_status"] != "200":
        raise ValueError("captura no exitosa")
    expected_path = f"books/{doc_id}.html"
    if entry["html_path"] != expected_path:
        raise ValueError("ruta HTML distinta del contrato")
    file_path = raw_dir / expected_path
    try:
        data = file_path.read_bytes()
    except OSError as e:
        raise ValueError("HTML local ausente o ilegible") from e
    if not data or str(len(data)) != entry["bytes"] or sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError("bytes o SHA-256 de la captura no coinciden")
    return data


@dataclass
class Extraction:
    books: list[dict]
    errors: list[dict]
    summary: dict


def extract_collection(manifest: Path, crawl_log: Path, raw_dir: Path) -> Extraction:
    manifest_rows = read_index(manifest, MANIFEST_FIELDS)
    acquisition = read_index(crawl_log, LOG_FIELDS)
    for doc_id, log_row in acquisition.items():
        if doc_id not in manifest_rows or log_row["source_url"] != manifest_rows[doc_id]["source_url"]:
            raise ValueError(f"log incompatible con manifiesto: {doc_id}")
    books, errors, times = [], [], []
    missing = partial = 0
    for doc_id, row in manifest_rows.items():
        url = row["source_url"]
        try:
            html = verified_html(raw_dir, doc_id, acquisition.get(doc_id))
        except ValueError as e:
            missing += 1
            errors.append(dict(doc_id=doc_id, source_url=url, field="__document__", reason=str(e)))
            continue
        started = perf_counter()
        fields, incidents = parse_book(html, doc_id, url, datetime.now(timezone.utc).isoformat())
        times.append((perf_counter() - started) * 1000)
        books.append(fields)
        errors.extend(incidents)
        partial += bool(incidents)
    upcs = Counter(b["book_id"] for b in books if b["book_id"] is not None)
    duplicates = {k: v for k, v in upcs.items() if v > 1}
    for row in books:
        if row["book_id"] in duplicates:
            errors.append(dict(doc_id=row["doc_id"], source_url=row["source_url"],
                               field="book_id", reason=f"UPC duplicado: {row['book_id']}"))
    n = len(manifest_rows)
    summary = {
        "manifest_documents": n, "processed_documents": len(books),
        "omitted_documents": missing, "partial_rows": partial,
        "coverage": len(books) / n if n else 0.0,
        "field_incidents": dict(sorted(Counter(e["field"] for e in errors).items())),
        "duplicate_upcs": duplicates,
        "extraction_latency_ms": {
            "mean": round(statistics.mean(times), 3) if times else None,
            "median": round(statistics.median(times), 3) if times else None,
        },
    }
    return Extraction(books, errors, summary)


def atomic_write(path: Path, writer) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile("w", encoding="utf-8", newline="", dir=path.parent,
                                delete=False) as f:
            temp = Path(f.name)
            writer(f)
        temp.replace(path)
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def write_csv(path: Path, fields: tuple[str, ...], records: list[dict]) -> None:
    def emit(f):
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)
    atomic_write(path, emit)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("data/raw/urls.csv"))
    parser.add_argument("--crawl-log", type=Path, default=Path("data/raw/crawl_log.csv"))
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/processed"))
    args = parser.parse_args(argv)
    try:
        result = extract_collection(args.manifest, args.crawl_log, args.raw_dir)
        write_csv(args.output_dir / "books_classical.csv", COLUMNS, result.books)
        write_csv(args.output_dir / "classical_errors.csv", ERROR_COLUMNS, result.errors)
        summary = json.dumps(result.summary, ensure_ascii=False, indent=2, sort_keys=True)
        atomic_write(args.output_dir / "classical_summary.json", lambda f: f.write(summary + "\n"))
        print(summary)
        return 1 if result.summary["omitted_documents"] or not result.books else 0
    except (OSError, ValueError, csv.Error) as e:
        print(f"Error M3: {e}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
