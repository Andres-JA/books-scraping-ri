"""M5: score extraction against the frozen manually verified reference."""
from __future__ import annotations

import math
import statistics
import unicodedata
from collections import Counter
from decimal import Decimal, InvalidOperation
from urllib.parse import urljoin, urlsplit

FIELDS = (
    "book_id", "title", "category", "description", "price", "currency",
    "rating", "available_stock", "number_of_reviews", "image_url",
)
KINDS = ("correct", "omission", "wrong", "invented")
INVALID = object()


def norm(value, field, source_url=""):
    """Normalize only representation; INVALID denotes nonnull, unparseable output."""
    if value is None or isinstance(value, str) and not value.strip():
        return None
    if isinstance(value, bool):
        return INVALID
    if field in {"rating", "available_stock", "number_of_reviews", "price"}:
        try:
            n = Decimal(str(value).strip())
        except (InvalidOperation, ValueError):
            return INVALID
        if not n.is_finite() or n < 0:
            return INVALID
        if field == "price":
            return n
        if n != n.to_integral_value() or field == "rating" and not 1 <= n <= 5:
            return INVALID
        return int(n)
    if not isinstance(value, str):
        return INVALID
    s = " ".join(unicodedata.normalize("NFC", value).split())
    if field == "currency":
        s = {"£": "GBP", "€": "EUR", "$": "USD"}.get(s, s.upper())
        # '$' is ambiguous in the general case: Books to Scrape never uses it.
        if value.strip() == "$" or len(s) != 3 or not s.isascii() or not s.isalpha():
            return INVALID
    elif field == "image_url":
        try:
            s = urljoin(source_url, s)
            parts = urlsplit(s)
            if parts.scheme not in {"http", "https"} or not parts.netloc or any(c.isspace() for c in s):
                return INVALID
        except ValueError:
            return INVALID
    return s


def index(rows, *, name, fields=()):
    result = {}
    for row in rows:
        doc_id = row.get("doc_id")
        if not isinstance(doc_id, str) or not doc_id:
            raise ValueError(f"{name}: invalid doc_id")
        if doc_id in result:
            raise ValueError(f"{name}: duplicate doc_id {doc_id}")
        missing = set(fields) - row.keys()
        if missing:
            raise ValueError(f"{name}: {doc_id} missing columns {sorted(missing)}")
        result[doc_id] = row
    return result


def ratio(a, b):
    return a / b if b else None


def score_bucket(counter):
    present = counter["gold_present"]
    nonnull = counter["predicted_present"]
    checked = counter["evidence_checked"]
    return {
        **{k: counter[k] for k in KINDS},
        "evaluated": counter["evaluated"],
        "gold_present": present,
        "correct_present": counter["correct_present"],
        "predicted_present_on_gold_present": counter["predicted_present_on_gold_present"],
        "accuracy": ratio(counter["correct"], counter["evaluated"]),
        "present_accuracy": ratio(counter["correct_present"], present),
        "completeness_on_present": ratio(counter["predicted_present_on_gold_present"], present),
        "nonnull_predictions": nonnull,
        "evidence_checked": checked,
        "evidence_unknown": nonnull - checked,
        "unsupported": counter["unsupported"],
        "unsupported_rate": ratio(counter["unsupported"], nonnull) if checked == nonnull else None,
        "unsupported_rate_among_checked": ratio(counter["unsupported"], checked),
    }


def evaluate(sample, gold, predictions, *, fields=FIELDS, execution=(), evidence=None,
             expected_sample_size=50):
    """Evaluate exactly the frozen sample. Extra predictions (full M3) are ignored.

    Execution: rows doc_id,status='ok'|'failed',elapsed_s,retries,api_cost. Unknown
    time/cost stays unknown. Evidence mapping (doc_id,field)->True|False|None.
    Gold must include exactly the sample and be normalized/valid. Missing
    prediction rows are treated as all null with a documented execution failure.
    """
    fields = tuple(fields)
    if not fields or len(set(fields)) != len(fields) or set(fields) - set(FIELDS):
        raise ValueError("invalid field selection")
    s = index(sample, name="sample", fields=("source_url",))
    if len(s) != expected_sample_size:
        raise ValueError(f"expected {expected_sample_size} unique sample IDs, got {len(s)}")
    g = index(gold, name="gold", fields=fields)
    if g.keys() != s.keys():
        raise ValueError("gold IDs must equal sample IDs")
    p = index(predictions, name="predictions", fields=fields)
    ex = index(execution, name="execution", fields=("status",))
    if ex.keys() - s.keys():
        raise ValueError("execution rows outside sample")
    evidence = evidence or {}
    stats = {f: Counter() for f in fields}
    stats_global = Counter()
    details, execution_details = [], []
    times, costs, retry_counts = [], [], []
    failed, missing, unknown_status = 0, 0, 0
    for doc_id, item in s.items():
        if not isinstance(item["source_url"], str) or not item["source_url"]:
            raise ValueError(f"missing source URL for {doc_id}")
        prediction = p.get(doc_id)
        record = ex.get(doc_id)
        status = record["status"] if record else None
        if status not in {None, "ok", "failed"}:
            raise ValueError(f"invalid execution status {doc_id}")
        if prediction is None:
            missing += 1
            if status == "ok":
                raise ValueError(f"execution ok but no prediction row {doc_id}")
            status = "failed"
        if status == "failed":
            failed += 1
        elif status is None:
            unknown_status += 1
        if record:
            for field, values in (("elapsed_s", times), ("api_cost", costs), ("retries", retry_counts)):
                raw = record.get(field)
                if raw is not None:
                    if isinstance(raw, bool):
                        raise ValueError(f"{field} invalid for {doc_id}")
                    try:
                        value = float(raw)
                    except (ValueError, TypeError):
                        raise ValueError(f"{field} invalid for {doc_id}") from None
                    if not math.isfinite(value) or value < 0 or field == "retries" and not value.is_integer():
                        raise ValueError(f"{field} invalid for {doc_id}")
                    values.append(value)
        execution_details.append({"doc_id": doc_id, "status": status, "missing_prediction": prediction is None})
        for f in fields:
            a = norm(g[doc_id][f], f, item["source_url"])
            raw = prediction[f] if prediction is not None else None
            b = norm(raw, f, item["source_url"])
            if a is INVALID:
                raise ValueError(f"invalid gold {doc_id}/{f}")
            kind = ("correct" if b is None else "invented") if a is None else (
                "omission" if b is None else "correct" if b is not INVALID and a == b else "wrong"
            )
            support = evidence.get((doc_id, f))
            if support is not None and not isinstance(support, bool):
                raise ValueError(f"invalid evidence verdict {doc_id}/{f}")
            c = Counter({kind: 1, "evaluated": 1})
            if a is not None:
                c["gold_present"] = 1
                c["correct_present"] = int(kind == "correct")
                c["predicted_present_on_gold_present"] = int(b is not None)
            if b is not None:
                c["predicted_present"] = 1
                c["evidence_checked"] = int(support is not None)
                c["unsupported"] = int(support is False)
            stats[f].update(c)
            stats_global.update(c)
            details.append({"doc_id": doc_id, "field": f, "classification": kind,
                            "gold": str(g[doc_id][f]) if isinstance(g[doc_id][f], Decimal) else g[doc_id][f],
                            "prediction": str(raw) if isinstance(raw, Decimal) else raw, "invalid_output": b is INVALID,
                            "evidence_supported": support if b is not None else None})
    n = len(s)
    return {
        "global": score_bucket(stats_global),
        "by_field": {f: score_bucket(c) for f, c in stats.items()},
        "details": details,
        "execution": {
            "sample_documents": n, "failed_documents": failed,
            "missing_prediction_rows": missing, "unknown_execution_status": unknown_status,
            "latency_documents": len(times), "mean_latency_s": statistics.mean(times) if times else None,
            "median_latency_s": statistics.median(times) if times else None,
            "latency_complete": len(times) == n,
            "cost_documents": len(costs), "mean_api_cost_recorded_documents": statistics.mean(costs) if costs else None,
            "cost_complete": len(costs) == n,
            "retry_documents": len(retry_counts), "recorded_retries": int(sum(retry_counts)) if retry_counts else None,
        },
        "execution_details": execution_details,
    }


def paired_delta(original, modified):
    """Both results must evaluate identical doc_id/field pairs and same raw gold."""
    def truth(result):
        return {(r["doc_id"], r["field"]): r["gold"] for r in result["details"]}
    if truth(original) != truth(modified):
        raise ValueError("robustness must compare same pairs and gold")
    return modified["global"]["accuracy"] - original["global"]["accuracy"]
