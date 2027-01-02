"""Pruebas independientes de A para el contrato M4; sin red ni modelo."""
import json
from hashlib import sha256
from unittest.mock import Mock

import pytest
from requests import Session

from src import llm_scraper as m4
from src.classical_scraper import ATTRIBUTES, COLUMNS
from src.llm_fields import INFERENCES

URL = "https://books.toscrape.com/catalogue/fixture_42/index.html"
HTML = """<ul class="breadcrumb"><li>Home</li><li>Books</li><li>Fiction</li>
<li>Corazón de invierno</li></ul><article class="product_page">
<div class="product_main"><h1>Corazón de invierno</h1><p class="star-rating Two"></p></div>
<div id="product_description"><h2>Product Description</h2></div>
<p>Una novela de nieve y amistad.</p>
<div id="product_gallery"><div class="carousel-inner"><img src="../../media/one.jpg"></div></div>
<table><tr><th>UPC</th><td>000042</td></tr>
<tr><th>Price (excl. tax)</th><td>£12.00</td></tr>
<tr><th>Price (incl. tax)</th><td>£12.00</td></tr>
<tr><th>Availability</th><td>In stock (0 available)</td></tr>
<tr><th>Number of reviews</th><td>0</td></tr></table></article>"""


@pytest.fixture(autouse=True)
def sin_red(monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("Se intentó llamar a la red")
    monkeypatch.setattr(Session, "request", deny)


def simulated(keys, fields, evidence):
    values = dict.fromkeys(keys)
    values.update(fields)
    quotes = dict.fromkeys(keys)
    quotes.update(evidence)
    client = Mock()
    client.generate.return_value = {"message": {"content": json.dumps({
        "fields": values, "evidence": quotes
    }, ensure_ascii=False)}}
    return client


def literal(html, fields, evidence):
    client = simulated(ATTRIBUTES, fields, evidence)
    source = {"doc_id": sha256(URL.encode()).hexdigest(), "source_url": URL}
    row = dict.fromkeys(COLUMNS)
    row.update(source)
    report = m4.extract_literal(client, html, row, source)
    return row, report["fields"]


def test_precio_sin_impuesto_no_sustenta_aunque_importes_coincidan():
    row, report = literal(HTML, {"price": "12.00", "currency": "GBP"}, {
        "price": "Price (excl. tax) £12.00",
        "currency": "Price (incl. tax) £12.00",
    })
    assert row["price"] is None and report["price"]["proposed"] == "12.00"
    assert report["price"]["status"] == "unsupported"
    assert row["currency"] == "GBP"


def test_descripcion_no_admite_resumen_aunque_cita_exista():
    row, report = literal(HTML, {"description": "nieve y amistad"}, {
        "description": "nieve y amistad"
    })
    assert row["description"] is None
    assert report["description"]["status"] == "unsupported"


def test_stock_y_resenas_cero_no_se_confunden_con_nulo():
    row, report = literal(HTML, {"available_stock": 0, "number_of_reviews": 0, "book_id": "000042"}, {
        "available_stock": "Availability In stock (0 available)",
        "number_of_reviews": "Number of reviews 0", "book_id": "UPC 000042",
    })
    assert row["available_stock"] == row["number_of_reviews"] == 0
    assert row["book_id"] == "000042"
    assert all(report[k]["status"] == "verified" for k in ("available_stock", "number_of_reviews", "book_id"))


def test_inferencia_sin_relacion_no_se_publica_como_validada():
    client = simulated(INFERENCES, {"main_topic": "Astronomy", "secondary_topics": ["Space travel"]},
                       {"main_topic": "nieve y amistad", "secondary_topics": "novela"})
    enriched = m4.extract_enrichment(client, {
        "doc_id": "fixture", "title": "Corazón de invierno",
        "description": "Una novela de nieve y amistad.",
    })
    assert enriched["main_topic"] is None or enriched["fields"]["main_topic"]["status"] != "verified"
    assert enriched["secondary_topics"] is None or enriched["fields"]["secondary_topics"]["status"] != "verified"


def test_cita_de_lista_no_sustenta_elemento_inventado():
    client = simulated(INFERENCES, {"keywords": ["snow", "rocket engines"]}, {"keywords": "nieve"})
    enriched = m4.extract_enrichment(client, {
        "doc_id": "fixture", "title": "Corazón de invierno",
        "description": "Una novela de nieve y amistad.",
    })
    assert "rocket engines" not in (enriched["keywords"] or []) or enriched["fields"]["keywords"]["status"] != "verified"


def test_valoracion_de_recomendacion_no_es_de_la_ficha():
    other = HTML.replace('class="star-rating Two"', 'class="star-rating Five related"')
    row, report = literal(other, {"rating": 5}, {"rating": "star-rating Five related"})
    assert row["rating"] is None
    assert report["rating"]["status"] == "unsupported"


def test_portada_de_otro_libro_no_sustenta_ficha_sin_portada():
    other = HTML.replace('<img src="../../media/one.jpg">', "").replace(
        "</article>", '<aside><article class="product_pod"><div class="carousel-inner">'
        '<img src="../../media/other.jpg"></div></article></aside></article>')
    row, report = literal(other, {"image_url": "https://books.toscrape.com/media/other.jpg"},
                          {"image_url": "../../media/other.jpg"})
    assert row["image_url"] is None
    assert report["image_url"]["status"] == "unsupported"


def test_upc_de_tabla_secundaria_no_sustenta_upc_ausente():
    other = HTML.replace('<tr><th>UPC</th><td>000042</td></tr>', "").replace(
        "</article>", '<aside><article class="product_pod"><table><tr><th>UPC</th>'
        '<td>999999</td></tr></table></article></aside></article>')
    row, report = literal(other, {"book_id": "999999"}, {"book_id": "UPC 999999"})
    assert row["book_id"] is None
    assert report["book_id"]["status"] == "unsupported"


def test_json_con_claves_duplicadas_agota_reintento():
    client = Mock()
    client.generate.return_value = {"message": {"content": '{"fields":{},"fields":{},"evidence":{}}'}}
    result, attempts = m4.ask(client, HTML, enrich=False)
    assert result is None and len(attempts) == 2
    assert all("duplicada" in a["error"] for a in attempts)
