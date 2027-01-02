"""Synthetic fixtures only: no model/network calls."""
import pytest
from src.m5_experiment import inspect_source, make_variant, equivalent, support_against_source
from src.validation import FIELDS

URL = "https://books.toscrape.com/catalogue/test/index.html"
HTML = """<html><body><ul class="breadcrumb"><li>Home</li><li>Books</li><li>Poetry</li><li>Winter</li></ul>
<article class="product_page"><div id="product_gallery"><div class="carousel-inner"><img alt="Winter" src="../../cover.jpg"></div></div>
<div class="product_main"><h1>Winter</h1><p class="star-rating Three"> </p></div>
<div id="product_description"><h2>Product Description</h2></div><p>Cold <em>days</em>.</p>
<table class="table-striped"><tr><th>UPC</th><td>000123</td></tr>
<tr><th>Price (incl. tax)</th><td>£3.40</td></tr><tr><th>Availability</th><td>In stock (0 available)</td></tr>
<tr><th>Number of reviews</th><td>0</td></tr></table></article></body></html>""".encode()


@pytest.mark.parametrize("kind", [0, 1, 2])
def test_variants_change_bytes_not_facts(kind):
    original, proof = inspect_source(HTML, URL)
    modified, note = make_variant(HTML, kind)
    assert modified != HTML and note
    assert equivalent(original, inspect_source(modified, URL)[0], URL)
    assert original["rating"] == 3
    assert original["available_stock"] == 0
    assert original["book_id"] == "000123"
    assert original["description"] == "Cold days."
    assert "£3.40" in proof["price"]


def test_absent_description_stays_absent():
    raw = HTML.replace(b'<div id="product_description"><h2>Product Description</h2></div><p>Cold <em>days</em>.</p>', b"")
    original = inspect_source(raw, URL)[0]
    assert original["description"] is None
    assert inspect_source(make_variant(raw, 2)[0], URL)[0]["description"] is None


def test_evidence_requires_matching_value_and_verified_claim():
    source = inspect_source(HTML, URL)[0]
    p = [{"doc_id": "a", **source}]
    p[0]["rating"] = 5
    s = [{"doc_id": "a", "source_url": URL}]
    evidence = {"a": {"fields": {f: {"status": "verified", "proposed": source[f], "evidence": "source"} for f in FIELDS}}}
    evidence["a"]["fields"]["title"]["status"] = "unsupported"
    result = support_against_source(p, {"a": source}, s, evidence)
    assert result["a", "book_id"]
    assert not result["a", "rating"]
    assert not result["a", "title"]


def test_source_rejects_duplicate_table_label():
    with pytest.raises(ValueError, match="duplicate table label"):
        inspect_source(HTML.replace(b"</table>", b"<tr><th>UPC</th><td>another</td></tr></table>"), URL)


def test_committed_experiment_artifacts_are_self_consistent():
    import csv, json
    from pathlib import Path
    from src.m5_experiment import digest, GOLD_SHA
    from src.validation import paired_delta
    root = Path("data/m5")
    exp = json.loads((root / "results.json").read_text(encoding="utf-8"))
    reference = Path("data/gold_standard/gold_extraction.csv")
    assert digest(reference.read_bytes()) == exp["gold_sha256"] == GOLD_SHA
    gold = {r["doc_id"]: r for r in csv.DictReader(reference.open(encoding="utf-8"))}
    manifest = list(csv.DictReader((root / "variant_manifest.csv").open(encoding="utf-8")))
    assert len({r["doc_id"] for r in manifest}) == 10 == len(manifest)
    for row in manifest:
        raw = (root / "variants/books" / (row["doc_id"] + ".html")).read_bytes()
        assert digest(raw) == row["variant_sha256"] != row["original_sha256"]
        assert equivalent(inspect_source(raw, row["source_url"])[0], gold[row["doc_id"]], row["source_url"])
    for score in exp["quality"].values():
        g=score["global"]
        assert g["evaluated"] == 500
        assert sum(g[k] for k in ("correct","wrong","omission","invented")) == 500
        assert g["accuracy"] == g["correct"] / 500
    for method, score in exp["robustness"].items():
        if score is None:
            assert method == "llm" and exp["llm_robustness_status"] == "pending_real_ollama"
            continue
        assert score["original"]["global"]["evaluated"] == 100
        assert score["modified"]["global"]["evaluated"] == 100
        assert score["delta_accuracy"] == paired_delta(score["original"], score["modified"])
