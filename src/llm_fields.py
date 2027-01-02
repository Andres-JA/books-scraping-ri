"""Validación de las respuestas de M4 contra la ficha original."""

import json
import re
from decimal import Decimal
from html import unescape
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from src.classical_scraper import (
    ATTRIBUTES,
    RATINGS,
    description,
    node_text,
    normalize,
    parse_count,
    parse_price,
    parse_stock,
)

INFERENCES = ("main_topic", "secondary_topics", "keywords", "target_audience")
LIST_FIELDS = {"secondary_topics", "keywords"}
ROW_LABELS = {
    "book_id": "UPC",
    "price": "Price (incl. tax)",
    "currency": "Price (incl. tax)",
    "available_stock": "Availability",
    "number_of_reviews": "Number of reviews",
}
INTEGER_FIELDS = {"rating": (1, 5), "available_stock": (0, None), "number_of_reviews": (0, None)}
DECIMAL_TEXT = re.compile(r"[0-9]+(?:\.[0-9]+)?")
STRING = {"type": "string", "minLength": 1}


def object_schema(properties: dict) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def response_schema(*, enrich: bool) -> dict:
    keys = INFERENCES if enrich else ATTRIBUTES
    field_types = {}
    for key in keys:
        definition = STRING
        if key in INTEGER_FIELDS:
            low, high = INTEGER_FIELDS[key]
            definition = {"type": "integer", "minimum": low}
            if high is not None:
                definition["maximum"] = high
        elif key in LIST_FIELDS:
            definition = {"type": "array", "items": STRING, "minItems": 1}
        field_types[key] = {"anyOf": [definition, {"type": "null"}]}
    evidence_types = {key: {"anyOf": [STRING, {"type": "null"}]} for key in keys}
    return object_schema({
        "fields": object_schema(field_types),
        "evidence": object_schema(evidence_types),
    })


def unique_object(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"clave JSON duplicada: {key}")
        result[key] = value
    return result


def is_text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def absolute_http(value: str) -> bool:
    try:
        parts = urlsplit(value)
        return parts.scheme in {"http", "https"} and bool(parts.hostname) and not re.search(r"\s", value)
    except ValueError:
        return False


def field_type_ok(key: str, value) -> bool:
    if value is None:
        return True
    if key in INTEGER_FIELDS:
        low, high = INTEGER_FIELDS[key]
        return type(value) is int and value >= low and (high is None or value <= high)
    if key in LIST_FIELDS:
        return isinstance(value, list) and bool(value) and all(is_text(item) for item in value)
    if not is_text(value):
        return False
    if key == "price":
        return bool(DECIMAL_TEXT.fullmatch(value))
    if key == "currency":
        return bool(re.fullmatch(r"[A-Z]{3}", value))
    if key == "image_url":
        return absolute_http(value)
    return True


def read_response(content: str, keys: tuple[str, ...]) -> tuple[dict, dict]:
    try:
        packet = json.loads(content, object_pairs_hook=unique_object)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("JSON inválido") from exc
    if not isinstance(packet, dict) or packet.keys() != {"fields", "evidence"}:
        raise ValueError("se esperaban los objetos fields y evidence")
    fields, evidence = packet["fields"], packet["evidence"]
    for group in (fields, evidence):
        if not isinstance(group, dict) or group.keys() != set(keys):
            raise ValueError("faltan campos requeridos o hay claves adicionales")
    for key in keys:
        if not field_type_ok(key, fields[key]):
            raise ValueError(f"tipo o valor inválido para {key}")
        if evidence[key] is not None and not is_text(evidence[key]):
            raise ValueError(f"tipo de evidencia inválido para {key}")
    return fields, evidence


class BookEvidence:
    """Comprueba propuestas del modelo sin rellenar valores ausentes."""

    def __init__(self, html: str, source_url: str):
        self.html = html
        self.source_url = source_url
        self.soup = BeautifulSoup(html, "html.parser")
        self.root = self.soup.select_one("article.product_page") or self.soup
        self.details = self.root.select_one(".product_main")
        self.rows = {}
        labels = {label.casefold() for label in ROW_LABELS.values()}
        tables = [table for table in self.root.select("table.table-striped") if self.belongs_to_main(table)]
        if not tables:
            tables = [table for table in self.root.find_all("table", recursive=False) if self.belongs_to_main(table)]
        if len(tables) != 1:
            return
        for row in tables[0].find_all("tr"):
            if row.find_parent("table") is not tables[0] or not self.belongs_to_main(row):
                continue
            label = node_text(row.find("th")).casefold()
            cell = row.find("td")
            if label in labels and cell is not None:
                self.rows.setdefault(label, []).append(node_text(cell))

    def belongs_to_main(self, tag) -> bool:
        for ancestor in (tag, *tag.parents):
            if ancestor is self.root:
                return True
            classes = {token.casefold() for token in ancestor.get("class", [])}
            if ancestor.name in {"aside", "nav", "article"} or classes & {
                "product_pod", "related", "related-products", "recommendation", "recommendations",
            }:
                return False
        return False

    def text_of(self, evidence: str) -> str:
        if "<" in evidence and evidence in self.html:
            return node_text(BeautifulSoup(evidence, "html.parser"))
        return normalize(unescape(evidence))

    def table_value(self, key: str, value, proof: str) -> bool:
        label = ROW_LABELS[key].casefold()
        cells = self.rows.get(label, [])
        if len(cells) != 1:
            return False
        cell = cells[0]
        quote = self.text_of(proof)
        # La cita debe identificar la fila, también si coinciden los dos precios.
        label_text = quote[:len(label)].casefold()
        if label_text != label or quote[len(label):].lstrip() != cell:
            return False
        if key == "book_id":
            return value == cell
        if key in {"price", "currency"}:
            price, currency = parse_price(cell)
            return Decimal(value) == price if key == "price" else value == currency
        if key == "available_stock":
            return value == parse_stock(cell)
        return value == parse_count(cell)

    def supports(self, key: str, value, proof: str) -> bool:
        if key in ROW_LABELS:
            return self.table_value(key, value, proof)
        if key == "rating":
            stars = self.details.find_all(class_="star-rating", recursive=False) if self.details else []
            stars = [star for star in stars if self.belongs_to_main(star)]
            if len(stars) != 1:
                return False
            classes = stars[0].get("class", [])
            ratings = {RATINGS[token.casefold()] for token in classes if token.casefold() in RATINGS}
            actual = " ".join(classes)
            return ratings == {value} and normalize(proof) in {actual, f'class="{actual}"'}
        if key == "image_url":
            covers = [cover for cover in self.root.select("#product_gallery img[src]")
                      if self.belongs_to_main(cover)]
            if len(covers) != 1:
                return False
            src = covers[0]["src"].strip()
            try:
                return bool(src) and unescape(proof.strip()) == src and value == urljoin(self.source_url, src)
            except ValueError:
                return False

        if key == "title":
            heading = self.details.find("h1") if self.details else self.root.find("h1")
            original = node_text(heading)
        elif key == "category":
            crumbs = self.soup.select(".breadcrumb li")
            original = node_text(crumbs[-2]) if len(crumbs) >= 4 else ""
            if original.casefold() in {"books", "home"}:
                return False
        else:
            original = description(self.root)
        quote = self.text_of(proof).strip()
        return bool(original and quote) and normalize(value) == original and quote in original


def supported_fields(fields: dict, evidence: dict, supports) -> tuple[dict, dict]:
    values = {}
    report = {}
    for key, value in fields.items():
        quote = evidence[key]
        failure = None
        if value is None and quote is None:
            state = "absent"
        elif value is not None and quote and supports(key, value, quote):
            state = "verified"
        else:
            state = "unsupported"
            failure = "valor o evidencia sin respaldo para este campo"
        values[key] = value if state == "verified" else None
        report[key] = {"proposed": value, "evidence": quote, "status": state, "error": failure}
    return values, report
