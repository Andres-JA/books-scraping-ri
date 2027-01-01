"""Developer tests using synthetic HTML, no network or LLM."""
import csv
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

from src import classical_scraper as m3
from src import downloader

URL = "https://books.toscrape.com/catalogue/test_1/index.html"
STAMP = "2027-01-01T00:00:00+00:00"

def fixture(upc="000123", more="", title="Café — un título completo muy largo " * 5,
            stock="In stock (0 available)", rating="Five", description=True):
    desc = '<div id="product_description"><h2>Product Description</h2></div><p>Un <em>café</em> &amp; té.</p><p>Segunda frase.</p>' if description else ""
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<ul class="breadcrumb"><li>Home</li><li>Books</li><li><a>Poetry</a></li><li>{title}</li></ul>
<article class="product_page"><div id="product_gallery"><img src="../../media/cover.jpg"></div>
<div class="product_main"><h1>{title}</h1><p class="star-rating {rating}"></p><p class="price_color">£9.00</p></div>
{desc}<h2>Product Information</h2><table class="table table-striped">
<tr><th>Number of reviews</th><td>0</td></tr><tr><th>Price (excl. tax)</th><td>£9.00</td></tr>
<tr><th>UPC</th><td>{upc}</td></tr><tr><th>Price (incl. tax)</th><td>£12.30</td></tr>
<tr><th>Availability</th><td>{stock}</td></tr></table>{more}</article></html>""".encode()

def parse(html):
    return m3.parse_book(html, sha256(URL.encode()).hexdigest(), URL, STAMP)

@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("No network allowed")
    monkeypatch.setattr(requests.Session, "request", fail)

def test_full_row_types_and_tax_inclusive_price():
    row, errors = parse(fixture())
    assert list(row) == list(m3.COLUMNS)
    assert row["book_id"] == "000123"
    assert row["title"] == m3.normalize("Café — un título completo muy largo " * 5)
    assert row["description"] == "Un café & té. Segunda frase."
    assert row["category"] == "Poetry"
    assert row["price"] == Decimal("12.30") and row["currency"] == "GBP"
    assert row["rating"] == 5
    assert row["available_stock"] == row["number_of_reviews"] == 0
    assert row["image_url"] == "https://books.toscrape.com/media/cover.jpg"
    assert row["source_url"] == URL and row["scraped_at"] == STAMP
    assert errors == []

@pytest.mark.parametrize("stock,rating,expected", [
    ("In stock", "", None), ("Out of stock", "One", 0),
    ("In stock (27 available)", "Three", 27),
    ("In stock (-1 available)", "Six", None),
])
def test_stock_rating_and_missing_description(stock, rating, expected):
    row, errors = parse(fixture(stock=stock, rating=rating, description=False))
    assert row["available_stock"] == expected
    assert row["description"] is None
    assert row["rating"] == {"One": 1, "Three": 3}.get(rating)
    fields = {e["field"] for e in errors}
    assert "description" in fields
    assert ("available_stock" in fields) == (expected is None)
    assert ("rating" in fields) == (row["rating"] is None)

def test_local_layout_changes_and_no_fallback_to_other_price():
    changed = (fixture().decode().replace('class="table table-striped"', 'class="changed"')
               .replace('class="product_main"', 'class="details"')
               .replace('<div id="product_description"><h2>Product Description</h2></div>',
                        '<h3>Product Description</h3>'))
    row, errs = parse(changed.encode())
    assert row["title"].startswith("Café") and row["book_id"] == "000123"
    assert row["description"] == "Un café & té. Segunda frase."
    changed = changed.replace('<tr><th>Price (incl. tax)</th><td>£12.30</td></tr>', "")
    row, errs = parse(changed.encode())
    assert row["price"] is None and row["currency"] is None
    assert {"price", "currency"} <= {e["field"] for e in errs}

def test_reject_invalid_values():
    html=fixture().decode().replace("£12.30", "£-12.30").replace(
        "<td>0</td>", "<td>none</td>").replace("../../media/cover.jpg", "javascript:alert(1)")
    row, errors = parse(html.encode())
    assert row["price"] is row["currency"] is row["number_of_reviews"] is row["image_url"] is None
    assert {"price", "currency", "number_of_reviews", "image_url"} <= {e["field"] for e in errors}

def capture(tmp_path: Path, htmls: list[bytes]):
    raw = tmp_path / "raw"
    raw.mkdir()
    manifest = raw / "urls.csv"
    with manifest.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["doc_id", "source_url", "catalogue_url", "discovered_at"])
        writer.writerows((sha256(u.encode()).hexdigest(),u,"https://books.toscrape.com/",STAMP)
                         for u in [URL.replace("test_1", f"test_{i+1}") for i in range(len(htmls))])
    session = Mock()
    from types import SimpleNamespace
    urls = [URL.replace("test_1", f"test_{i+1}") for i in range(len(htmls))]
    session.get.side_effect = [SimpleNamespace(status_code=200, content=h,
         headers={"Content-Type":"text/html"},url=u) for h,u in zip(htmls,urls,strict=True)]
    report = downloader.download_all(session, manifest, raw)
    assert report.coverage == 1.0
    return raw, manifest, raw / "crawl_log.csv"

def test_manifest_to_downloader_to_csv(tmp_path, monkeypatch):
    monkeypatch.setattr(downloader,"sleep", Mock())
    raw, manifest, log = capture(tmp_path, [fixture(), fixture(description=False)])
    out = tmp_path / "processed"
    assert m3.main(["--manifest",str(manifest),"--crawl-log",str(log),"--raw-dir",str(raw),"--output-dir",str(out)]) == 0
    with (out/"books_classical.csv").open(encoding="utf-8") as f:
        reader=csv.DictReader(f)
        assert reader.fieldnames == list(m3.COLUMNS)
        rows=list(reader)
    assert len(rows)==2 and len({r["doc_id"] for r in rows})==2
    assert rows[0]["book_id"] == rows[1]["book_id"] == "000123"
    assert rows[0]["number_of_reviews"]=="0" and rows[1]["description"]==""
    assert rows[0]["scraped_at"].endswith("+00:00")
    errors=list(csv.DictReader((out/"classical_errors.csv").open(encoding="utf-8")))
    assert sum(e["reason"].startswith("UPC duplicado") for e in errors)==2
    assert any(e["field"]=="description" for e in errors)

def test_corrupt_file_omitted_and_empty_fields_preserved(tmp_path,monkeypatch):
    monkeypatch.setattr(downloader,"sleep", Mock())
    raw, manifest, log = capture(tmp_path,[fixture(),fixture(upc="000456")])
    doc_id=sha256(URL.encode()).hexdigest()
    (raw/"books"/f"{doc_id}.html").write_bytes(b"changed")
    result=m3.extract_collection(manifest,log,raw)
    assert result.summary["omitted_documents"]==1
    assert result.summary["coverage"]==0.5
    assert len(result.books)==1 and result.books[0]["book_id"]=="000456"
    assert result.errors[0]["field"]=="__document__"

def test_duplicate_manifest_id_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(downloader,"sleep",Mock())
    raw, manifest, log = capture(tmp_path,[fixture()])
    with manifest.open("a", encoding="utf-8") as f:
        f.write(manifest.read_text().splitlines()[1]+"\n")
    with pytest.raises(ValueError, match="duplicado"):
        m3.extract_collection(manifest, log, raw)


def test_inline_text_real_spaces_and_line_breaks():
    html = (fixture(title="Ma<em>ñana</em> <strong>azul</strong>\n\t— café").decode()
            .replace("Un <em>café</em> &amp; té.", "caf<em>é</em>,<br>más\n <b>té</b> y <!--invisible-->pan."))
    row, _ = parse(html.encode())
    assert row["title"] == "Mañana azul — café"
    assert row["description"] == "café, más té y pan. Segunda frase."


@pytest.mark.parametrize("details_class", ["product_main", "renamed-details"])
def test_rating_ignores_recommendation_inside_details(details_class):
    html = (fixture(rating="Three").decode()
            .replace('class="product_main"', f'class="{details_class}"')
            .replace('<p class="star-rating Three"></p>',
                     '<aside><p class="star-rating Five"></p></aside><p class="star-rating Three"></p>'))
    row, errors = parse(html.encode())
    assert row["rating"] == 3
    assert not any(e["field"] == "rating" for e in errors)


def test_no_rating_when_only_nested_recommendation_in_details():
    html = fixture().decode().replace('<p class="star-rating Five"></p>',
        '<div class="product_pod"><p class="star-rating Five"></p></div>')
    row, errors = parse(html.encode())
    assert row["rating"] is None
    assert any(e["field"] == "rating" for e in errors)


def test_conflicting_primary_rating_is_unknown():
    html = fixture().decode().replace('<p class="star-rating Five"></p>',
        '<p class="star-rating Five"></p><p class="star-rating Two"></p>')
    row, errors = parse(html.encode())
    assert row["rating"] is None
    assert any(e["field"] == "rating" for e in errors)


def test_rating_node_must_not_itself_be_a_secondary_section():
    html = fixture().decode().replace('<p class="star-rating Five"></p>',
        '<aside class="star-rating Five">Another book</aside>')
    row, errors = parse(html.encode())
    assert row["rating"] is None
    assert any(e["field"] == "rating" for e in errors)
