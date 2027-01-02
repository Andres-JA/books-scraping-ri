"""M5 timing adapter for the unchanged classical extractor."""
from __future__ import annotations

from datetime import datetime, timezone
from time import perf_counter
from .validation import FIELDS, INVALID, index, norm


def measure_classical(sample, acquisition, raw_dir, *, scraper=None, clock=perf_counter):
    """Read/verify local bytes, parse with frozen M3, validate, log every doc.

    Inputs already loaded/frozen. Common acquisition is excluded. No network.
    It returns rows (including null row on failure), execution records and field
    incident records. Pass M3 module as scraper in tests; normal run imports it.
    """
    if scraper is None:
        from . import classical_scraper as scraper
    s = index(sample, name="sample", fields=("source_url",))
    rows, execution, incidents = [], [], []
    for doc_id, item in s.items():
        start = clock()
        url = item["source_url"]
        timestamp = datetime.now(timezone.utc).isoformat()
        result = {"doc_id": doc_id, "source_url": url, "scraped_at": timestamp,
                  **dict.fromkeys(FIELDS)}
        status, error = "ok", None
        try:
            entry = acquisition.get(doc_id)
            if entry is not None and entry["source_url"] != url:
                raise ValueError("sample URL differs from acquisition log")
            html = scraper.verified_html(raw_dir, doc_id, entry)
            extracted, errors = scraper.parse_book(html, doc_id, url, timestamp)
            if extracted.get("doc_id") != doc_id or extracted.get("source_url") != url:
                raise ValueError("unexpected output identity")
            if set(FIELDS) - extracted.keys():
                raise ValueError("missing output attributes")
            invalid = [f for f in FIELDS if norm(extracted[f], f, url) is INVALID]
            if invalid:
                raise ValueError(f"invalid output attributes: {invalid}")
            result = extracted
            incidents.extend(errors)
        except Exception as exc:  # per-document failure, not an excluded denominator
            status, error = "failed", f"{type(exc).__name__}: {exc}"
        elapsed_s = clock() - start
        execution.append({"doc_id": doc_id, "method": "classical", "variant": "original",
                          "elapsed_s": elapsed_s, "status": status, "retries": 0,
                          "api_cost": None, "error": error})
        rows.append(result)
    return rows, execution, incidents
