"""Revalidar propuestas guardadas de M4 y aplicar decisiones semánticas explícitas."""

import argparse
import json
from pathlib import Path

from src.classical_scraper import COLUMNS, LOG_FIELDS, MANIFEST_FIELDS, normalize, read_index, verified_html, write_csv
from src.llm_fields import BookEvidence, supported_fields
from src.llm_scraper import validate_enrichment, write_jsonl


def load_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def proposed(records):
    return (
        {key: report["proposed"] for key, report in records.items()},
        {key: report["evidence"] for key, report in records.items()},
    )


def apply_decision(row, field, decision):
    candidate = row["fields"][field]
    if candidate["status"] != "pending_semantic_review" or (
        decision["value"], decision["evidence"]
    ) != (candidate["proposed"], candidate["evidence"]):
        raise ValueError(f"decisión incompatible con la propuesta de {field}")
    if not isinstance(decision["reason"], str) or not decision["reason"].strip():
        raise ValueError(f"falta la justificación para {field}")
    row[field] = candidate["proposed"]
    candidate.update(status="semantic_reviewed", review=decision["reason"])


def revalidate(source, output, approvals):
    sample = read_index(Path("data/gold_standard/sample_50.csv"), MANIFEST_FIELDS)
    logs = read_index(Path("data/raw/crawl_log.csv"), LOG_FIELDS)
    books = read_index(source / "books_llm.csv", set(COLUMNS))
    evidence = load_jsonl(source / "llm_evidence.jsonl")
    enrichment = load_jsonl(source / "books_enriched.jsonl")
    if list(sample) != list(books) or any(
        list(sample) != [row["doc_id"] for row in records] for records in (evidence, enrichment)
    ):
        raise ValueError("las salidas no corresponden a la muestra fija")
    decisions = {(item["doc_id"], item["field"]): item for item in approvals}
    if len(decisions) != len(approvals):
        raise ValueError("hay decisiones duplicadas")
    result = []
    for literal, saved in zip(evidence, enrichment, strict=True):
        key = literal["doc_id"]
        row = books[key]
        old_basis = (row["title"], row["description"])
        if literal["fields"]:
            html = verified_html(Path("data/raw"), key, logs[key]).decode("utf-8")
            verifier = BookEvidence(html, row["source_url"])
            values, report = supported_fields(*proposed(literal["fields"]), verifier.supports)
            for field in ("title", "description", "category"):
                if values[field] is not None:
                    values[field] = normalize(values[field])
            row.update(values)
            literal.update(fields=report, status="partial" if any(v["error"] for v in report.values()) else "ok")
        if saved["fields"]:
            if old_basis != (row["title"] or "", row["description"] or ""):
                raise ValueError(f"cambió la base de enriquecimiento de {key}")
            checked = validate_enrichment(row, *proposed(saved["fields"]), saved["attempts"])
            saved.update(checked)
            for field in checked["fields"]:
                decision = decisions.pop((key, field), None)
                if decision is not None:
                    apply_decision(saved, field, decision)
            saved["status"] = "partial" if any(
                item["status"] in {"pending_semantic_review", "unsupported"} for item in saved["fields"].values()
            ) else "ok"
        result.append(row)
    if decisions:
        raise ValueError("hay decisiones sin propuesta correspondiente")
    write_csv(output / "books_llm.csv", COLUMNS, result)
    write_jsonl(output / "llm_evidence.jsonl", evidence)
    write_jsonl(output / "books_enriched.jsonl", enrichment)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=Path("data/processed"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/processed"))
    parser.add_argument("--approvals", type=Path, default=Path("data/processed/m4_semantic_review.jsonl"))
    args = parser.parse_args()
    revalidate(args.input_dir, args.output_dir, load_jsonl(args.approvals))


if __name__ == "__main__":
    main()
