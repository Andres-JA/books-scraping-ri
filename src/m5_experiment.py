"""M5: frozen-source quality evaluation and paired offline robustness."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import random
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Comment
from requests import Session
from src import classical_scraper as classic, llm_scraper as llm
from src.measure_classical import measure_classical
from src.validation import FIELDS, evaluate, index, norm, paired_delta

ROOT = Path("data")
OUT = ROOT / "m5"
GOLD_SHA = "e68c056425bf0d32012b4bfd935c4af711384eb13b6a48bb1ebf7f66e2925d74"
SEED = 2027
EXPECTED_MODEL = "f72c60cabf6237b07f6e632b2c48d533cef25eda2efbd34bed21c5e9c01e6225"
RATINGS = {"One": 1, "Two": 2, "Three": 3, "Four": 4, "Five": 5}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def write_json(path, value):
    classic.atomic_write(path, lambda f: json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False))


def csv_out(path, rows):
    if rows:
        classic.write_csv(path, tuple(rows[0]), rows)


def text(node):
    return " ".join(node.get_text().split())


def unique(items, label):
    if len(items) != 1:
        raise ValueError(f"{label}: expected one source element, got {len(items)}")
    return items[0]


def inspect_source(data, url):
    """Independent structural reading for this frozen capture and our variants.

    Does not call M3 or M4. Locates the article by the h1, table by its
    labelled facts, cover by alt, rating by the title's siblings. Returns
    source facts and concrete HTML excerpts for auditing.
    """
    soup = BeautifulSoup(data, "html.parser", from_encoding="utf-8")
    h1 = unique(soup.find_all("h1"), "title")
    article = h1.find_parent("article")
    if article is None:
        raise ValueError("main article missing")
    title = text(h1)
    bread = unique([u for u in soup.find_all("ul") if
                    len(u.find_all("li", recursive=False)) == 4
                    and text(u.find_all("li", recursive=False)[-1]) == title], "breadcrumbs")
    cat = bread.find_all("li", recursive=False)[-2]
    heading = [h for h in article.find_all("h2") if text(h) == "Product Description"]
    paragraph = None
    if heading:
        marker = unique(heading, "description").parent
        paragraph = marker.find_next_sibling()
        if paragraph is None or paragraph.name != "p":
            raise ValueError("description text missing after heading")
    rows = {}
    for tr in article.find_all("tr"):
        th, td = tr.find("th"), tr.find("td")
        if th is not None and td is not None:
            label = text(th)
            if label in rows:
                raise ValueError(f"duplicate table label {label}")
            rows[label] = (text(td), tr)
    price, price_el = rows["Price (incl. tax)"]
    match = re.fullmatch(r"£([0-9]+(?:\.[0-9]+)?)", price)
    if not match:
        raise ValueError("unexpected price in original data")
    stock, stock_el = rows["Availability"]
    stock_match = re.fullmatch(r"In stock\s*\((\d+) available\)", stock)
    if not stock_match:
        raise ValueError("unexpected stock in original data")
    rating = unique([p for p in h1.parent.find_all("p", recursive=False)
                     if set(p.get("class", [])) & RATINGS.keys()], "rating")
    stars = unique([RATINGS[c] for c in rating.get("class", []) if c in RATINGS], "stars")
    cover = unique([im for im in article.find_all("img", src=True) if im.get("alt") == title], "cover")
    values = dict(zip(FIELDS, [rows["UPC"][0], title, text(cat), text(paragraph) if paragraph else None,
                               match[1], "GBP", stars, int(stock_match[1]),
                               int(rows["Number of reviews"][0]), urljoin(url, cover["src"])]))
    elements = dict(zip(FIELDS, [rows["UPC"][1], h1, cat, paragraph, price_el, price_el, rating,
                                 stock_el, rows["Number of reviews"][1], cover]))
    excerpts = {k: str(v) if v is not None else None for k, v in elements.items()}
    return values, excerpts


def equivalent(first, second, url):
    return all(norm(first[f], f, url) == norm(second[f], f, url) for f in FIELDS)


def make_variant(raw, kind):
    """Preserve all visible facts and rating classes; alter layout only."""
    soup = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    article = unique(soup.select("article.product_page"), "original article")
    if kind == 0:
        changes = {"breadcrumb": "m5-path", "product_main": "m5-details",
                   "carousel-inner": "m5-gallery-items"}
        for tag in soup.find_all(class_=True):
            tag["class"] = [changes.get(c, c) for c in tag["class"]]
        gallery = unique(article.select("#product_gallery"), "gallery")
        gallery["id"] = "m5-cover"
        note = "renombrar clases de ruta, detalles y galería; cambiar id de portada"
    elif kind == 1:
        table = unique(article.find_all("table"), "table")
        rows = table.find_all("tr", recursive=False)
        if not rows:
            rows = table.find_all("tr")
        for row in reversed(rows):
            parent = row.parent
            parent.append(row.extract())
        table["class"] = ["m5-information"]
        note = "invertir orden de filas conservando etiquetas y valores; renombrar tabla"
    elif kind == 2:
        title = unique(article.find_all("h1"), "title")
        wrapper = soup.new_tag("span", attrs={"class": "m5-inline"})
        for child in list(title.contents):
            wrapper.append(child.extract())
        title.append(wrapper)
        title.insert_before(Comment("m5: ruido de maquetación, sin hechos nuevos"))
        marker = article.select_one("#product_description")
        if marker:
            marker["id"] = "m5-description"
        note = "envolver título con span, añadir comentario y renombrar id de descripción"
    else:
        raise ValueError("unknown variant")
    return soup.encode("utf-8"), note


def support_against_source(pred, source, sample, supplied=None):
    """Non-null outputs are supported iff they match independently read facts;
    for LLM additionally require verified evidence linked to that exact value.
    """
    pi = index(pred, name="pred", fields=FIELDS)
    result = {}
    for member in sample:
        key, url = member["doc_id"], member["source_url"]
        for f in FIELDS:
            if key not in pi or norm(pi[key][f], f, url) is None:
                continue
            same = norm(pi[key][f], f, url) == norm(source[key][f], f, url)
            if supplied is not None:
                report = supplied.get(key, {}).get("fields", {}).get(f, {})
                same = same and report.get("status") == "verified" and bool(report.get("evidence")) and (
                    norm(report.get("proposed"), f, url) == norm(pi[key][f], f, url))
            result[key, f] = bool(same)
    return result


def llm_execution(evidence):
    return [{"doc_id": x["doc_id"], "status": "failed" if x["status"] == "error" else "ok",
             "elapsed_s": x["elapsed_ms"] / 1000, "retries": x["retries"], "api_cost": None}
            for x in evidence]


def evaluate_pair(sample, gold, pred, facts, execution, evidence=None):
    return evaluate(sample, gold, pred, expected_sample_size=len(sample), execution=execution,
                    evidence=support_against_source(pred, facts, sample, evidence))


def prepare(out=OUT):
    sample = read_csv(ROOT / "gold_standard/sample_50.csv")
    gold_path = ROOT / "gold_standard/gold_extraction.csv"
    if digest(gold_path.read_bytes()) != GOLD_SHA:
        raise ValueError("gold hash differs from the frozen M4 reference")
    gold = read_csv(gold_path)
    si = index(sample, name="sample", fields=("source_url",))
    gi = index(gold, name="gold", fields=FIELDS)
    if len(si) != 50 or si.keys() != gi.keys():
        raise ValueError("expected the same 50 frozen documents")
    logs = classic.read_index(ROOT / "raw/crawl_log.csv", classic.LOG_FIELDS)
    manifest = classic.read_index(ROOT / "raw/urls.csv", classic.MANIFEST_FIELDS)
    facts, excerpts, originals = {}, {}, {}
    for key, row in si.items():
        url = row["source_url"]
        if manifest[key]["source_url"] != url or logs[key]["source_url"] != url:
            raise ValueError("source identity changed")
        raw = classic.verified_html(ROOT / "raw", key, logs[key])
        source, proof = inspect_source(raw, url)
        if not equivalent(source, gi[key], url):
            raise ValueError(f"gold does not match independent source reading: {key}")
        facts[key], excerpts[key], originals[key] = source, proof, raw
    chosen_ids = sorted(random.Random(SEED).sample(sorted(si), 10))
    pair = [si[k] for k in chosen_ids]
    pair_gold = [gi[k] for k in chosen_ids]
    varlogs, records, variant_facts = {}, [], {}
    for i, row in enumerate(pair):
        key, url = row["doc_id"], row["source_url"]
        raw, note = make_variant(originals[key], i % 3)
        vals, proof = inspect_source(raw, url)
        if not equivalent(vals, gi[key], url) or not equivalent(vals, facts[key], url):
            raise ValueError(f"variant changed facts: {key}")
        path = out / "variants" / "books" / f"{key}.html"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        varlogs[key] = dict(logs[key], sha256=digest(raw), bytes=str(len(raw)))
        records.append({"doc_id": key, "source_url": url, "original_sha256": digest(originals[key]),
                        "variant_sha256": digest(raw), "transform": note,
                        "gold_fields_preserved": len(FIELDS)})
        variant_facts[key] = vals
    csv_out(out / "sample_10.csv", pair)
    csv_out(out / "variant_manifest.csv", records)
    csv_out(out / "variant_crawl_log.csv", list(varlogs.values()))

    classical_saved = read_csv(ROOT / "processed/books_classical.csv")
    classical_rows, classic_time, _ = measure_classical(sample, logs, ROOT / "raw")
    # Timings must correspond to the same output; timestamps are not evaluated.
    cs = index(classical_saved, name="M3", fields=FIELDS)
    for row in classical_rows:
        key, url = row["doc_id"], row["source_url"]
        if not equivalent(row, cs[key], url):
            raise ValueError("M3 rerun differs from merged M3 output")
    llm_saved = read_csv(ROOT / "processed/books_llm.csv")
    if index(llm_saved, name="M4", fields=FIELDS).keys() - si.keys():
        raise ValueError("M4 output has out-of-sample IDs")
    evidence = index(read_jsonl(ROOT / "processed/llm_evidence.jsonl"), name="M4 evidence")
    if set(evidence) - set(si):
        raise ValueError("M4 evidence has out-of-sample IDs")
    prediction_ids = {r["doc_id"] for r in llm_saved}
    execution = llm_execution(list(evidence.values()))
    for entry in execution:
        if entry["doc_id"] not in prediction_ids:
            entry["status"] = "failed"
    global_scores = {
        "classical": evaluate_pair(sample, gold, classical_rows, facts, classic_time),
        "llm": evaluate_pair(sample, gold, llm_saved, facts, execution, evidence),
    }
    classic_original, orig_time, _ = measure_classical(pair, logs, ROOT / "raw")
    classic_variant, var_time, _ = measure_classical(pair, varlogs, out / "variants")
    classic_robust = {
        "original": evaluate_pair(pair, pair_gold, classic_original, facts, orig_time),
        "modified": evaluate_pair(pair, pair_gold, classic_variant, variant_facts, var_time),
    }
    classic_robust["delta_accuracy"] = paired_delta(classic_robust["original"], classic_robust["modified"])
    csv_out(out / "classical_original.csv", classic_original)
    csv_out(out / "classical_modified.csv", classic_variant)
    csv_out(out / "classical_50_timing.csv", classic_time)
    csv_out(out / "classical_original_timing.csv", orig_time)
    csv_out(out / "classical_modified_timing.csv", var_time)
    failures = []
    for method, score in global_scores.items():
        for row in score["details"]:
            if row["classification"] == "correct":
                continue
            key, field = row["doc_id"], row["field"]
            field_report = evidence.get(key, {}).get("fields", {}).get(field, {}) if method == "llm" else {}
            failures.append({**row, "method": method, "source_url": si[key]["source_url"],
                             "html_sha256": digest(originals[key]),
                             "source_html": excerpts[key][field], "proposed_value": field_report.get("proposed"),
                             "proposed_evidence": field_report.get("evidence"), "rejection_reason": field_report.get("error")})
    llm_run = json.loads((ROOT / "processed/m4_run.json").read_text(encoding="utf-8"))
    experiment = {"gold_sha256": GOLD_SHA, "sample_sha256": digest((ROOT / "gold_standard/sample_50.csv").read_bytes()),
                  "sample_seed": SEED, "frozen_m3_m4_commit": "6cdf191bbad2e397ae7851bb9ae5b884b7d0fc16",
                  "classical_machine": platform.platform(), "llm_50_machine": llm_run["hardware"],
                  "latency_scope": "M3: leer/verificar HTML, parsear y validar tipos; M4: leer/verificar HTML, inferencia literal, validación y reintentos; no descargas ni enriquecimiento. La revalidación posterior de M4 no se cronometró. Hardware distinto; no interpretar como benchmark controlado.",
                  "llm_50_model": llm_run["model"], "llm_50_digest": llm_run["model_digest"],
                  "quality": global_scores, "robustness": {"classical": classic_robust, "llm": None},
                  "evidence_rejections_m4": sum(f["status"] == "unsupported" for e in evidence.values() for f in e["fields"].values()),
                  "failures": failures,
                  "llm_robustness_status": "pending_real_ollama"}
    write_json(out / "results.json", experiment)
    report(out, experiment)
    return pair, pair_gold, logs, varlogs, facts, variant_facts, experiment


def run_llm(out=OUT):
    pair, gold, logs, varlogs, facts, variant_facts, experiment = prepare(out)
    run = json.loads((ROOT / "processed/m4_run.json").read_text(encoding="utf-8"))
    if run["options"] != llm.OPTIONS or run["prompts"]["literal_system"] != llm.LITERAL_PROMPT:
        raise ValueError("frozen model configuration differs")
    if run["model_digest"] != EXPECTED_MODEL or run["model"] != llm.DEFAULT_MODEL:
        raise ValueError("M4 model provenance differs")
    with Session() as session:
        session.trust_env = False
        client = llm.OllamaClient(session, llm.DEFAULT_MODEL, run["timeout_seconds"])
        metadata = client.metadata()
        if metadata["model_digest"] != EXPECTED_MODEL or metadata["ollama_version"] != run["ollama_version"]:
            raise ValueError(f"model/version mismatch: {metadata}")
        scores = {}
        # Compare literal extraction only; enrichment is outside the ten fields.
        for label, raw_dir, acquisition, source in (
                ("original", ROOT / "raw", logs, facts),
                ("modified", out / "variants", varlogs, variant_facts)):
            rows, proofs = [], []
            for member in pair:
                key = member["doc_id"]
                start = perf_counter()
                row = dict.fromkeys(classic.COLUMNS)
                row.update(member, scraped_at=datetime.now(timezone.utc).isoformat())
                try:
                    raw = classic.verified_html(raw_dir, key, acquisition[key]).decode("utf-8")
                    proof = llm.extract_literal(client, raw, row, member)
                except ValueError as exc:
                    proof = llm.evidence_report(member, {}, [], "error", str(exc))
                proof["elapsed_ms"] = round((perf_counter()-start)*1000, 3)
                rows.append(row)
                proofs.append(proof)
                print(label, key[:12], proof["status"], proof["elapsed_ms"], flush=True)
                csv_out(out / f"llm_{label}.csv", rows)
                llm.write_jsonl(out / f"llm_{label}_evidence.jsonl", proofs)
            scores[label] = evaluate_pair(pair, gold, rows, source, llm_execution(proofs), index(proofs, name="evidence"))
        scores["delta_accuracy"] = paired_delta(scores["original"], scores["modified"])
        experiment["robustness"]["llm"] = scores
        experiment["llm_robustness_status"] = "completed_real_ollama"
        experiment["llm_robustness_run"] = {**metadata, "options": llm.OPTIONS, "hardware": {"platform": platform.platform(), "processor": platform.processor(), "logical_cpus": os.cpu_count()},
                                             "timeout_seconds": run["timeout_seconds"]}
    write_json(out / "results.json", experiment)
    report(out, experiment)


def report(out, exp):
    rows = []
    for method, score in exp["quality"].items():
        for field, bucket in [("global", score["global"]), *score["by_field"].items()]:
            rows.append({"method": method, "field": field, **bucket})
    csv_out(out / "quality_metrics.csv", rows)
    robust = []
    for method, score in exp["robustness"].items():
        if score is None:
            continue
        for label in ("original", "modified"):
            for field, bucket in [("global",score[label]["global"]), *score[label]["by_field"].items()]:
                robust.append({"method": method, "variant": label, "field": field, **bucket,
                               "delta_accuracy": score["delta_accuracy"] if label == "modified" and field == "global" else None})
    csv_out(out / "robustness_metrics.csv", robust)
    # Choose varied failure types/fields before filling the remaining examples.
    errors = sorted(exp["failures"], key=lambda e: (e["field"], e["doc_id"]))
    examples, seen_fields, seen_docs = [], set(), set()
    for e in errors:
        if e["field"] not in seen_fields and e["doc_id"] not in seen_docs:
            examples.append(e); seen_fields.add(e["field"]); seen_docs.add(e["doc_id"])
    for e in errors:
        if len(examples) >= 10:
            break
        if e["doc_id"] not in seen_docs:
            examples.append(e); seen_docs.add(e["doc_id"])
    csv_out(out / "error_examples.csv", examples)
    lines = ["# M5 — resultados de evaluación", "", "Referencia: 50 fichas × 10 campos; 500 comparaciones por método.",
             "", "| Método | Exactitud | Exactitud presente | Completitud presente | Omisiones | Erróneos | Inventados | Errores ejecución |",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for method, score in exp["quality"].items():
        g=score["global"]
        lines.append(f"| {method} | {g['accuracy']:.2%} | {g['present_accuracy']:.2%} | {g['completeness_on_present']:.2%} | {g['omission']} | {g['wrong']} | {g['invented']} | {score['execution']['failed_documents']} |")
    lines += ["", "## Exactitud por campo", "", "| Campo | Clásico | LLM |", "|---|---:|---:|"]
    for f in FIELDS:
        lines.append(f"| {f} | {exp['quality']['classical']['by_field'][f]['accuracy']:.2%} | {exp['quality']['llm']['by_field'][f]['accuracy']:.2%} |")
    lines += ["", "## Latencia", "", exp["latency_scope"], "", "| Método | Media (s/doc) | Mediana (s/doc) | Coste API |", "|---|---:|---:|---|"]
    for method, score in exp["quality"].items():
        e=score["execution"]
        lines.append(f"| {method} | {e['mean_latency_s']:.5f} | {e['median_latency_s']:.5f} | No aplica (local) |")
    lines += ["", "## Evidencia", "", f"M4 rechazó {exp['evidence_rejections_m4']} propuestas literales, que se mantienen nulas. La tasa de salidas no nulas sin respaldo se informa separadamente de las invenciones en quality_metrics.csv.",
              "", "## Robustez", "", "| Método | Original | Modificado | Delta (puntos porcentuales) |", "|---|---:|---:|---:|"]
    for method, score in exp["robustness"].items():
        if score is None:
            lines.append(f"| {method} | Pendiente de corrida real | Pendiente | — |")
        else:
            lines.append(f"| {method} | {score['original']['global']['accuracy']:.2%} | {score['modified']['global']['accuracy']:.2%} | {score['delta_accuracy']*100:+.2f} |")
    lines += ["", "Latencia emparejada y errores por documento están en results.json; los CSV muestran valores y evidencia. La variante no es una captura descargada: su registro copia metadatos de origen y cambia únicamente bytes/hash para verificación local.", "", "## Errores concretos (evidencia íntegra en error_examples.csv)", ""]
    for e in examples:
        v=str(e["gold"])
        lines.append(f"- {e['method']} / `{e['doc_id'][:12]}` / {e['field']}: {e['classification']}. Gold: {v[:180]}{'…' if len(v)>180 else ''}; propuesta: {str(e['proposed_value'])[:180]}; motivo: {e['rejection_reason']}.")
    lines += ["", "## Interpretación", "",
              "La exactitud incluye coincidencias nulo/nulo; la exactitud sobre presentes evita que estas inflen el resultado. Una omisión puede ser consecuencia de un rechazo conservador por evidencia, no necesariamente de una invención. No se modificaron M3/M4 para mejorar resultados en la muestra congelada.",
              "Las diez variantes tienen exactamente los mismos hechos que sus originales, comprobados por una lectura estructural independiente. Los resultados de robustez sólo se presentan como reales cuando hay ejecución registrada."]
    g = exp["quality"]["llm"]["global"]
    lines += [f"En las fichas originales, M4 conserva {g['correct_present']} de {g['gold_present']} atributos presentes. La mayor parte de las omisiones se concentra en descripciones, stock y categoría: las descripciones recortadas y las pruebas de tabla sin etiqueta completa no superan la política conservadora de evidencia. Los ejemplos de UPC, categoría y rating también muestran propuestas incongruentes rechazadas. La tasa de invenciones publicadas es distinta de las propuestas incorrectas descartadas.", "En M3, las pérdidas ante el renombrado de clases se concentran en categoría y portada: el contenido original sigue presente, pero los selectores no lo reconocen. No se corrige el extractor en el experimento.", "El resultado de 50 fichas no mide el enriquecimiento inferido ni la recuperación de información; esos análisis son etapas posteriores."]
    (out / "report.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
    # SVG simple, accesible, sin dependencias adicionales.
    series=[]
    for method, s in exp["quality"].items():
        series.append((method, s["global"]["accuracy"], s["execution"]["median_latency_s"]))
    maxlat=max(x[2] for x in series)
    parts=['<svg xmlns="http://www.w3.org/2000/svg" width="760" height="260" viewBox="0 0 760 260" role="img" aria-label="Exactitud global y mediana de latencia por método">',
           '<rect width="760" height="260" fill="#fff"/><g font-family="sans-serif" fill="#152235"><text x="20" y="28" font-size="20">M5 — exactitud y latencia literal</text>',
           '<text x="20" y="62">Exactitud (0–100 %)</text><text x="405" y="62">Latencia mediana (segundos)</text>']
    for i,(name,acc,lat) in enumerate(series):
        y=100+i*70; color=("#00796b","#e65100")[i]
        parts += [f'<text x="20" y="{y-5}">{name}</text><rect x="20" y="{y}" width="{280*acc:.3f}" height="24" fill="{color}"/><text x="310" y="{y+18}">{acc:.1%}</text>',
                  f'<text x="405" y="{y-5}">{name}</text><rect x="405" y="{y}" width="{280*lat/maxlat:.3f}" height="24" fill="{color}"/><text x="700" y="{y+18}">{lat:.3f}</text>']
    parts += ['<text x="20" y="245" font-size="12">Hardware diferente; comparación descriptiva, no benchmark controlado.</text></g></svg>']
    (out/"quality_latency.svg").write_text("".join(parts), encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=["prepare","llm"], default="prepare")
    parser.add_argument("--output", type=Path, default=OUT)
    args = parser.parse_args(argv)
    if args.phase == "prepare":
        prepare(args.output)
    else:
        run_llm(args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
