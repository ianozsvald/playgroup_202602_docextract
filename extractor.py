"""Unified extraction orchestrator — OpenRouter (sync), Doubleword Batch API (async), V7 Go (async).

Backend is auto-detected from model registry: Doubleword (dw-*), V7 Go (v7-*), else OpenRouter.
Doubleword and V7 runs use checkpoint/resume; V7 maps each TSV row to a V7 entity (see providers/v7/client.py).
"""

import argparse
import asyncio
import csv
import json
import os
import sys
from datetime import datetime

import providers.cerebras.client as llm_cerebras
import providers.fireworks.client as llm_fireworks
import providers.google.client as llm_google
import providers.nebius.client as llm_nebius
import providers.openrouter.client as llm_openrouter
from providers.cerebras.models import CEREBRAS_MODELS
from providers.fireworks.models import FIREWORKS_MODELS
from providers.nebius.models import NEBIUS_MODELS
from providers.doubleword.models import DOUBLEWORD_MODELS
from providers.google.models import GOOGLE_MODELS
from providers.openrouter.models import OPENROUTER_MODELS
from providers.v7.models import V7_MODELS
from utils import get_logger, sanitize_error_message

log = get_logger("extractor")

IN_FILENAME = "data/playgroup_dev_in.tsv"
STATS_FILENAME = "data/extraction_stats.csv"
CALL_LOG_FILENAME = "data/extraction_call_log.csv"

ALL_FIELDS = [
    "charity_number",
    "charity_name",
    "report_date",
    "income_annually_in_british_pounds",
    "spending_annually_in_british_pounds",
    "address__postcode",
    "address__post_town",
    "address__street_line",
]

PROMPT_TEMPLATE = """You are an expert at extracting information from UK charity financial documents.
You are given a block of text extracted from a UK charity financial document.
Extract the following fields and output them as a JSON block:

- charity_number: the registered charity number (digits only, e.g. "1132766")
- charity_name: the full name of the charity (e.g. "The Sanata Charitable Trust")
- report_date: the reporting period end date in YYYY-MM-DD format
- income_annually_in_british_pounds: total annual income as a number (e.g. 255653.00)
- spending_annually_in_british_pounds: total annual expenditure/outgoings as a number (e.g. 258287.00)
- address__postcode: UK postcode (e.g. "SY3 7PQ")
- address__post_town: the town/city of the charity address (e.g. "SHREWSBURY")
- address__street_line: the street address line (e.g. "58 TRINITY STREET")

Only include fields you are confident about. Output ONLY the JSON block, nothing else.

```
{
    "charity_number": "1132766",
    "charity_name": "The Sanata Charitable Trust",
    "report_date": "2015-12-31",
    "income_annually_in_british_pounds": 255653.00,
    "spending_annually_in_british_pounds": 258287.00,
    "address__postcode": "SY3 7PQ",
    "address__post_town": "SHREWSBURY",
    "address__street_line": "58 TRINITY STREET"
}
```

The raw text from the document follows:

"""

ADDRESS_FIELDS = {"address__postcode", "address__post_town", "address__street_line"}
NUMERIC_FIELDS = {"income_annually_in_british_pounds", "spending_annually_in_british_pounds"}

ALL_MODELS = {**OPENROUTER_MODELS, **DOUBLEWORD_MODELS, **V7_MODELS, **GOOGLE_MODELS, **CEREBRAS_MODELS, **NEBIUS_MODELS, **FIREWORKS_MODELS}


def _mod_tag(multimodal):
    return "[MM]" if multimodal else "[text]"


def _format_value(key, value):
    if value is None:
        return None
    if key in NUMERIC_FIELDS:
        try:
            num = float(str(value).replace(",", "").replace("£", "").strip())
            return f"{num:.2f}"
        except (ValueError, TypeError):
            return None
    str_val = str(value).strip()
    str_val = str_val.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    if key in ADDRESS_FIELDS:
        str_val = str_val.upper()
    return str_val.replace(" ", "_")


def _parse_llm_response(response_text):
    if not response_text:
        return {}
    try:
        data = json.loads(response_text)
    except json.JSONDecodeError:
        return {}
    result = {}
    for key, value in data.items():
        formatted = _format_value(key, value)
        if formatted is not None and formatted != "":
            result[key] = formatted
    return result


def _row_to_tsv_line(fields):
    sorted_pairs = sorted(f"{k}={v}" for k, v in fields.items())
    return "\t".join(sorted_pairs)


CALL_LOG_FIELDS = ["datetime", "provider", "model_short_name", "model_full_name", "tier", "multimodal",
                    "row_num", "pdf_filename", "status", "elapsed_secs",
                    "prompt_tokens", "completion_tokens", "cost_usd", "fields_extracted", "error"]


def _append_call_log(row_data):
    write_header = not os.path.exists(CALL_LOG_FILENAME)
    with open(CALL_LOG_FILENAME, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CALL_LOG_FIELDS)
        if write_header:
            writer.writeheader()
        writer.writerow(row_data)


def _stats_row(provider, model_short_name, model_cfg, total, rows_with_values, rows_empty, field_counts,
               total_elapsed_secs=0.0, total_prompt_tokens=0, total_completion_tokens=0, total_cost_usd=0.0,
               batch_id=""):
    return {
        "datetime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "provider": provider,
        "model_short_name": model_short_name,
        "model_full_name": model_cfg["model"],
        "tier": model_cfg.get("tier", ""),
        "multimodal": model_cfg.get("multimodal", False),
        "price_in": model_cfg.get("price_in", 0),
        "price_out": model_cfg.get("price_out", 0),
        "ctx": model_cfg.get("ctx", 0),
        "total": total,
        "rows_with_values": rows_with_values,
        "rows_empty": rows_empty,
        "total_elapsed_secs": round(total_elapsed_secs, 2),
        "total_prompt_tokens": total_prompt_tokens,
        "total_completion_tokens": total_completion_tokens,
        "total_cost_usd": round(total_cost_usd, 6),
        "avg_secs_per_row": round(total_elapsed_secs / total, 2) if total else 0,
        "avg_cost_per_row": round(total_cost_usd / total, 6) if total else 0,
        **{f: field_counts.get(f, 0) for f in ALL_FIELDS},
        "batch_id": batch_id,
    }


def _append_stats(provider, model_short_name, model_cfg, total, rows_with_values, rows_empty, field_counts,
                   total_elapsed_secs=0.0, total_prompt_tokens=0, total_completion_tokens=0, total_cost_usd=0.0,
                   batch_id=""):
    fieldnames = (["datetime", "provider", "model_short_name", "model_full_name", "tier", "multimodal",
                   "price_in", "price_out", "ctx",
                   "total", "rows_with_values", "rows_empty",
                   "total_elapsed_secs", "total_prompt_tokens", "total_completion_tokens", "total_cost_usd",
                   "avg_secs_per_row", "avg_cost_per_row"] + ALL_FIELDS + ["batch_id"])
    row = _stats_row(provider, model_short_name, model_cfg, total, rows_with_values, rows_empty, field_counts,
                     total_elapsed_secs, total_prompt_tokens, total_completion_tokens, total_cost_usd, batch_id)
    write_header = not os.path.exists(STATS_FILENAME)
    with open(STATS_FILENAME, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if write_header:
            writer.writeheader()
        writer.writerow(row)
    log.debug("Stats appended to {}", STATS_FILENAME)


def _atomic_upsert_rows(filename, fieldnames, provider, model_short_name, new_rows):
    existing_rows = []
    if os.path.exists(filename):
        with open(filename, newline="") as f:
            existing_rows = list(csv.DictReader(f))
    identity = (provider.strip().lower(), model_short_name.strip().lower())
    filtered_rows = [
        row for row in existing_rows
        if (row.get("provider", "").strip().lower(), row.get("model_short_name", "").strip().lower()) != identity
    ]
    tmp_filename = filename + ".tmp"
    with open(tmp_filename, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(filtered_rows)
        writer.writerows(new_rows)
        f.flush()
    os.replace(tmp_filename, filename)


def _matching_evidence_rows(filename, provider, model_short_name):
    if not os.path.exists(filename):
        return []
    identity = (provider.strip().lower(), model_short_name.strip().lower())
    with open(filename, newline="") as f:
        return [
            row for row in csv.DictReader(f)
            if (row.get("provider", "").strip().lower(), row.get("model_short_name", "").strip().lower()) == identity
        ]


def _matching_evidence_count(filename, provider, model_short_name):
    return len(_matching_evidence_rows(filename, provider, model_short_name))


def _sync_failed_row_indices(tsv_lines: list[str]) -> set[int]:
    """Row indices to retry: an error line, or a blank line with no values."""
    return {i for i, line in enumerate(tsv_lines) if not line or line.startswith("error=")}


def _sync_tsv_counts(tsv_lines: list[str]) -> tuple[int, int, dict[str, int]]:
    """Rows with values, empty rows, and per-field fill counts for a sync-provider TSV."""
    rows_with_values = 0
    field_counts: dict[str, int] = {}
    for line in tsv_lines:
        keys = [pair.split("=", 1)[0] for pair in line.split("\t") if "=" in pair and not pair.startswith("error=")]
        if not keys:
            continue
        rows_with_values += 1
        for key in keys:
            field_counts[key] = field_counts.get(key, 0) + 1
    return rows_with_values, len(tsv_lines) - rows_with_values, field_counts


def _sync_retry_state(out_filename: str, retry_failed: bool, provider_label: str, model_short_name: str):
    """Return (status, retry_rows, prior_lines). status is 'skipped' or None to continue."""
    if not os.path.exists(out_filename):
        return None, None, []
    if not retry_failed:
        return "skipped", None, []
    with open(out_filename) as f:
        prior_tsv_lines = [line.rstrip("\n") for line in f]
    retry_rows = _sync_failed_row_indices(prior_tsv_lines)
    if not retry_rows:
        log.info("[{}] Nothing to retry for {}: every row already has values",
                 provider_label, model_short_name)
        return "skipped", None, prior_tsv_lines
    log.info("[{}] Retrying {} failed row(s) for {}: {}",
             provider_label, len(retry_rows), model_short_name, sorted(retry_rows))
    return None, retry_rows, prior_tsv_lines


def _extend_sync_retry_totals(provider, model_short_name, retry_rows, call_log_rows,
                              total_elapsed_secs, total_prompt_tokens, total_completion_tokens,
                              total_cost_usd):
    """On retry, keep prior call-log rows and add prior stats totals."""
    if retry_rows is None:
        return call_log_rows, total_elapsed_secs, total_prompt_tokens, total_completion_tokens, total_cost_usd
    prior_call_rows = _matching_evidence_rows(CALL_LOG_FILENAME, provider, model_short_name)
    prior_stats = next(iter(_matching_evidence_rows(STATS_FILENAME, provider, model_short_name)), {})
    total_elapsed_secs += float(prior_stats.get("total_elapsed_secs") or 0)
    total_prompt_tokens += int(float(prior_stats.get("total_prompt_tokens") or 0))
    total_completion_tokens += int(float(prior_stats.get("total_completion_tokens") or 0))
    total_cost_usd += float(prior_stats.get("total_cost_usd") or 0)
    return prior_call_rows + call_log_rows, total_elapsed_secs, total_prompt_tokens, total_completion_tokens, total_cost_usd


def _print_summary(provider, model_short_name, multimodal, rows_with_values, rows_empty, field_counts,
                    total_elapsed_secs=None, total_prompt_tokens=None, total_completion_tokens=None,
                    total_cost_usd=None, rows_error=0):
    total = rows_with_values + rows_empty
    log.info("[{}] {} {} summary", provider, model_short_name, _mod_tag(multimodal))
    log.info("  Rows with values : {}/{}", rows_with_values, total)
    rows_no_values = rows_empty - rows_error
    if rows_error:
        log.error("  Rows errored     : {}/{}", rows_error, total)
        log.info("  Rows empty       : {}/{}", rows_no_values, total)
    else:
        log.info("  Rows empty       : {}/{}", rows_empty, total)
    if total_elapsed_secs is not None:
        log.info("  Total time       : {:.1f}s", total_elapsed_secs)
    if total_prompt_tokens is not None:
        log.info("  Total tokens     : {} in / {} out", total_prompt_tokens, total_completion_tokens)
    if total_cost_usd is not None:
        log.info("  Total cost       : ${:.6f}", total_cost_usd)
    if field_counts:
        log.info("  Fields found (out of rows with values):")
        for field, count in sorted(field_counts.items()):
            log.info("    {}: {}/{}", field, count, rows_with_values)


# ═══════════════════════════════════════════════════════════════════
#  OpenRouter backend (synchronous, one row at a time)
# ═══════════════════════════════════════════════════════════════════

def _run_openrouter(model_short_name, retry_failed=False):
    """Run extraction for one OpenRouter model. Returns status: 'completed', 'skipped', or 'failed'.

    With retry_failed=True and an existing TSV, only error/blank rows are re-called; good rows are kept.
    """
    model_cfg = OPENROUTER_MODELS[model_short_name]
    model = model_cfg["model"]
    multimodal = model_cfg["multimodal"]
    max_ctx_tokens = model_cfg.get("ctx")
    out_filename = f"data/playgroup_dev_extracted__openrouter__{model_short_name}.tsv"
    tmp_filename = out_filename + ".tmp"

    with open(IN_FILENAME) as f:
        expected_rows = sum(1 for _ in f)
    retry_rows = None
    prior_tsv_lines: list[str] = []
    if os.path.exists(out_filename) and retry_failed:
        status, retry_rows, prior_tsv_lines = _sync_retry_state(
            out_filename, True, "OpenRouter", model_short_name
        )
        if status == "skipped":
            return "skipped"
    elif os.path.exists(out_filename):
        if not model_cfg.get("require_complete_evidence"):
            log.warning("[OpenRouter] Skipping {} {}: {} already exists",
                        model_short_name, _mod_tag(multimodal), out_filename)
            return "skipped"
        with open(out_filename) as f:
            output_rows = sum(1 for _ in f)
        call_log_rows = _matching_evidence_rows(CALL_LOG_FILENAME, "OpenRouter", model_short_name)
        stats_rows = _matching_evidence_rows(STATS_FILENAME, "OpenRouter", model_short_name)
        complete = output_rows == expected_rows and len(call_log_rows) == expected_rows and len(stats_rows) == 1
        usable = complete and int(stats_rows[0].get("rows_with_values", 0)) > 0
        usage_complete = complete and all(row.get("error") != "usage unavailable from provider response" for row in call_log_rows)
        if usable and usage_complete:
            log.warning("[OpenRouter] Skipping {} {}: {} already exists with complete evidence",
                        model_short_name, _mod_tag(multimodal), out_filename)
            return "skipped"
        raise RuntimeError(
            f"[OpenRouter] Existing output for '{model_short_name}' is incomplete or unusable: "
            f"TSV rows={output_rows}/{expected_rows}, call-log rows={len(call_log_rows)}/{expected_rows}, "
            f"stats rows={len(stats_rows)}/1. Preserve the files and resolve or remove them explicitly before retrying."
        )

    log.info("[OpenRouter] Model: {} ({}) {}", model_short_name, model, _mod_tag(multimodal))
    log.info("[OpenRouter] Output: {}", out_filename)

    price_in = model_cfg.get("price_in", 0)
    price_out = model_cfg.get("price_out", 0)

    rows_with_values = 0
    rows_empty = 0
    field_counts = {}
    total_elapsed_secs = 0.0
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_cost_usd = 0.0
    call_log_rows = []
    usage_omitted = False

    csv.field_size_limit(10 * 1024 * 1024)
    with open(IN_FILENAME, "r") as infile, open(tmp_filename, "w") as outfile:
        reader = csv.reader(infile, delimiter="\t", quoting=csv.QUOTE_NONE)
        for row_num, row in enumerate(reader):
            assert len(row) == 6, f"Expected 6 cols, got {len(row)} in row {row_num}"
            pdf_filename, _keys, text_djvu2hocr, text_tesseract411, text_tesseractmarch2020, text_combined = row

            if retry_rows is not None and row_num not in retry_rows:
                outfile.write(prior_tsv_lines[row_num] + "\n")
                continue

            log.info("[OpenRouter] Processing row {}: {}", row_num, pdf_filename)
            call_log_base = {
                "datetime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "provider": "OpenRouter",
                "model_short_name": model_short_name,
                "model_full_name": model,
                "tier": model_cfg.get("tier", ""),
                "multimodal": multimodal,
                "row_num": row_num,
                "pdf_filename": pdf_filename,
            }
            try:
                result = llm_openrouter.call_llm(model, PROMPT_TEMPLATE, text_combined, max_ctx_tokens=max_ctx_tokens)
                fields = _parse_llm_response(result["text"])
            except Exception as e:
                error_msg = sanitize_error_message(str(e)).replace("\t", " ").replace("\n", " ")
                line = f"error={error_msg}"
                outfile.write(line + "\n")
                rows_empty += 1
                log.error("[OpenRouter] -> ERROR: {}", error_msg[:120])
                call_log_rows.append({**call_log_base, "status": "error", "elapsed_secs": 0,
                                      "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0,
                                      "fields_extracted": 0, "error": error_msg[:500]})
                continue

            row_cost = (result["prompt_tokens"] * price_in + result["completion_tokens"] * price_out) / 1_000_000
            total_elapsed_secs += result["elapsed_secs"]
            total_prompt_tokens += result["prompt_tokens"]
            total_completion_tokens += result["completion_tokens"]
            total_cost_usd += row_cost

            line = _row_to_tsv_line(fields)
            outfile.write(line + "\n")

            if fields:
                rows_with_values += 1
                log.info("  [OpenRouter] -> {}  [{}s, ${:.6f}]", line[:100], result['elapsed_secs'], row_cost)
                for key in fields:
                    field_counts[key] = field_counts.get(key, 0) + 1
            else:
                rows_empty += 1
                log.warning("  [OpenRouter] -> (no values extracted)  [{}s]", result['elapsed_secs'])

            usage_available = result.get("usage_available", False)
            usage_omitted = usage_omitted or not usage_available
            call_log_rows.append({**call_log_base, "status": "ok" if fields else "empty",
                                  "elapsed_secs": result["elapsed_secs"],
                                  "prompt_tokens": result["prompt_tokens"],
                                  "completion_tokens": result["completion_tokens"],
                                  "cost_usd": round(row_cost, 6),
                                  "fields_extracted": len(fields),
                                  "error": "" if usage_available else "usage unavailable from provider response"})
        outfile.flush()

    if retry_rows is not None:
        with open(tmp_filename) as f:
            merged_lines = [line.rstrip("\n") for line in f]
        rows_with_values, rows_empty, field_counts = _sync_tsv_counts(merged_lines)
        call_log_rows, total_elapsed_secs, total_prompt_tokens, total_completion_tokens, total_cost_usd = (
            _extend_sync_retry_totals(
                "OpenRouter", model_short_name, retry_rows, call_log_rows,
                total_elapsed_secs, total_prompt_tokens, total_completion_tokens, total_cost_usd,
            )
        )

    _print_summary("OpenRouter", model_short_name, multimodal, rows_with_values, rows_empty, field_counts,
                   total_elapsed_secs, total_prompt_tokens, total_completion_tokens, total_cost_usd)
    stats_row = _stats_row("OpenRouter", model_short_name, model_cfg, rows_with_values + rows_empty,
                           rows_with_values, rows_empty, field_counts, total_elapsed_secs, total_prompt_tokens,
                           total_completion_tokens, total_cost_usd)
    stats_fields = (["datetime", "provider", "model_short_name", "model_full_name", "tier", "multimodal",
                     "price_in", "price_out", "ctx", "total", "rows_with_values", "rows_empty",
                     "total_elapsed_secs", "total_prompt_tokens", "total_completion_tokens", "total_cost_usd",
                     "avg_secs_per_row", "avg_cost_per_row"] + ALL_FIELDS + ["batch_id"])
    _atomic_upsert_rows(CALL_LOG_FILENAME, CALL_LOG_FIELDS, "OpenRouter", model_short_name, call_log_rows)
    _atomic_upsert_rows(STATS_FILENAME, stats_fields, "OpenRouter", model_short_name, [stats_row])
    all_errors = all(row["status"] == "error" for row in call_log_rows)
    with open(tmp_filename) as f:
        all_error_lines = all(line.startswith("error=") for line in f)
    if rows_with_values == 0 or all_errors or all_error_lines:
        raise RuntimeError(f"[OpenRouter] '{model_short_name}' produced no usable rows; preserved temporary output and stopped before scoring")
    if usage_omitted:
        raise RuntimeError(f"[OpenRouter] '{model_short_name}' omitted usage data; preserved temporary output and stopped for review")
    os.replace(tmp_filename, out_filename)
    return "completed"


# ═══════════════════════════════════════════════════════════════════
#  Google backend (synchronous, one row at a time — mirrors OpenRouter)
# ═══════════════════════════════════════════════════════════════════

def _run_google(model_short_name, retry_failed=False):
    """Run extraction for one Google Gemini model. Returns status: 'completed', 'skipped', or 'failed'.

    With retry_failed=True and an existing TSV, only error/blank rows are re-called; good rows are kept.
    """
    model_cfg = GOOGLE_MODELS[model_short_name]
    model = model_cfg["model"]
    multimodal = model_cfg["multimodal"]
    max_ctx_tokens = model_cfg.get("ctx")
    out_filename = f"data/playgroup_dev_extracted__google__{model_short_name}.tsv"
    tmp_filename = out_filename + ".tmp"

    retry_rows = None
    prior_tsv_lines: list[str] = []
    if os.path.exists(out_filename):
        status, retry_rows, prior_tsv_lines = _sync_retry_state(
            out_filename, retry_failed, "Google", model_short_name
        )
        if status == "skipped":
            if not retry_failed:
                log.warning("[Google] Skipping {} {}: {} already exists",
                            model_short_name, _mod_tag(multimodal), out_filename)
            return "skipped"

    log.info("[Google] Model: {} ({}) {}", model_short_name, model, _mod_tag(multimodal))
    log.info("[Google] Output: {}", out_filename)

    price_in = model_cfg.get("price_in", 0)
    price_out = model_cfg.get("price_out", 0)

    rows_with_values = 0
    rows_empty = 0
    field_counts = {}
    total_elapsed_secs = 0.0
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_cost_usd = 0.0
    call_log_rows = []

    csv.field_size_limit(10 * 1024 * 1024)
    with open(IN_FILENAME, "r") as infile, open(tmp_filename, "w") as outfile:
        reader = csv.reader(infile, delimiter="\t", quoting=csv.QUOTE_NONE)
        for row_num, row in enumerate(reader):
            assert len(row) == 6, f"Expected 6 cols, got {len(row)} in row {row_num}"
            pdf_filename, _keys, _text_djvu2hocr, _text_tesseract411, _text_tesseractmarch2020, text_combined = row

            if retry_rows is not None and row_num not in retry_rows:
                outfile.write(prior_tsv_lines[row_num] + "\n")
                continue

            log.info("[Google] Processing row {}: {}", row_num, pdf_filename)
            call_log_base = {
                "datetime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "provider": "Google",
                "model_short_name": model_short_name,
                "model_full_name": model,
                "tier": model_cfg.get("tier", ""),
                "multimodal": multimodal,
                "row_num": row_num,
                "pdf_filename": pdf_filename,
            }
            try:
                result = llm_google.call_llm(model_short_name, PROMPT_TEMPLATE, text_combined,
                                             max_ctx_tokens=max_ctx_tokens)
                fields = _parse_llm_response(result["text"])
            except Exception as e:
                error_msg = sanitize_error_message(str(e)).replace("\t", " ").replace("\n", " ")
                line = f"error={error_msg}"
                outfile.write(line + "\n")
                rows_empty += 1
                log.error("[Google] -> ERROR: {}", error_msg[:120])
                call_log_rows.append({**call_log_base, "status": "error", "elapsed_secs": 0,
                                      "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0,
                                      "fields_extracted": 0, "error": error_msg[:500]})
                continue

            row_cost = (result["prompt_tokens"] * price_in + result["completion_tokens"] * price_out) / 1_000_000
            total_elapsed_secs += result["elapsed_secs"]
            total_prompt_tokens += result["prompt_tokens"]
            total_completion_tokens += result["completion_tokens"]
            total_cost_usd += row_cost

            line = _row_to_tsv_line(fields)
            outfile.write(line + "\n")

            if fields:
                rows_with_values += 1
                log.info("  [Google] -> {}  [{}s, ${:.6f}]", line[:100], result['elapsed_secs'], row_cost)
                for key in fields:
                    field_counts[key] = field_counts.get(key, 0) + 1
            else:
                rows_empty += 1
                log.warning("  [Google] -> (no values extracted)  [{}s]", result['elapsed_secs'])

            call_log_rows.append({**call_log_base, "status": "ok" if fields else "empty",
                                  "elapsed_secs": result["elapsed_secs"],
                                  "prompt_tokens": result["prompt_tokens"],
                                  "completion_tokens": result["completion_tokens"],
                                  "cost_usd": round(row_cost, 6),
                                  "fields_extracted": len(fields),
                                  "error": ""})
        outfile.flush()

    if retry_rows is not None:
        with open(tmp_filename) as f:
            merged_lines = [line.rstrip("\n") for line in f]
        rows_with_values, rows_empty, field_counts = _sync_tsv_counts(merged_lines)
        call_log_rows, total_elapsed_secs, total_prompt_tokens, total_completion_tokens, total_cost_usd = (
            _extend_sync_retry_totals(
                "Google", model_short_name, retry_rows, call_log_rows,
                total_elapsed_secs, total_prompt_tokens, total_completion_tokens, total_cost_usd,
            )
        )

    _print_summary("Google", model_short_name, multimodal, rows_with_values, rows_empty, field_counts,
                   total_elapsed_secs, total_prompt_tokens, total_completion_tokens, total_cost_usd)
    stats_row = _stats_row("Google", model_short_name, model_cfg, rows_with_values + rows_empty,
                           rows_with_values, rows_empty, field_counts, total_elapsed_secs, total_prompt_tokens,
                           total_completion_tokens, total_cost_usd)
    stats_fields = (["datetime", "provider", "model_short_name", "model_full_name", "tier", "multimodal",
                     "price_in", "price_out", "ctx", "total", "rows_with_values", "rows_empty",
                     "total_elapsed_secs", "total_prompt_tokens", "total_completion_tokens", "total_cost_usd",
                     "avg_secs_per_row", "avg_cost_per_row"] + ALL_FIELDS + ["batch_id"])
    _atomic_upsert_rows(CALL_LOG_FILENAME, CALL_LOG_FIELDS, "Google", model_short_name, call_log_rows)
    _atomic_upsert_rows(STATS_FILENAME, stats_fields, "Google", model_short_name, [stats_row])
    all_errors = all(row["status"] == "error" for row in call_log_rows)
    with open(tmp_filename) as f:
        all_error_lines = all(line.startswith("error=") for line in f)
    if rows_with_values == 0 or all_errors or all_error_lines:
        raise RuntimeError(f"[Google] '{model_short_name}' produced no usable rows; preserved temporary output and stopped before scoring")
    os.replace(tmp_filename, out_filename)
    return "completed"


# ═══════════════════════════════════════════════════════════════════
#  Cerebras backend (direct API, synchronous per-row — mirrors Google)
# ═══════════════════════════════════════════════════════════════════

def _cerebras_failed_row_indices(tsv_lines: list[str]) -> set[int]:
    """Row indices to retry: an error line, or a blank line (no values and no recorded error)."""
    return _sync_failed_row_indices(tsv_lines)


def _cerebras_tsv_counts(tsv_lines: list[str]) -> tuple[int, int, dict[str, int]]:
    """Rows with values, empty rows, and per-field fill counts for a Cerebras TSV."""
    return _sync_tsv_counts(tsv_lines)


def _run_cerebras(model_short_name, retry_failed=False):
    """Run extraction for one Cerebras model. Returns status: 'completed', 'skipped', or 'failed'.

    With retry_failed=True and an existing TSV, only error/blank rows are re-called; good rows are kept
    as-is and the cumulative stats and call log are extended rather than replaced.
    """
    model_cfg = CEREBRAS_MODELS[model_short_name]
    model = model_cfg["model"]
    multimodal = model_cfg["multimodal"]
    max_ctx_tokens = model_cfg.get("ctx")
    out_filename = f"data/playgroup_dev_extracted__cerebras__{model_short_name}.tsv"
    tmp_filename = out_filename + ".tmp"

    retry_rows = None  # None = call every row
    prior_tsv_lines: list[str] = []
    if os.path.exists(out_filename):
        if not retry_failed:
            log.warning("[Cerebras] Skipping {} {}: {} already exists",
                        model_short_name, _mod_tag(multimodal), out_filename)
            return "skipped"
        with open(out_filename) as f:
            prior_tsv_lines = [line.rstrip("\n") for line in f]
        retry_rows = _cerebras_failed_row_indices(prior_tsv_lines)
        if not retry_rows:
            log.info("[Cerebras] Nothing to retry for {}: every row already has values", model_short_name)
            return "skipped"
        log.info("[Cerebras] Retrying {} failed row(s) for {}: {}",
                 len(retry_rows), model_short_name, sorted(retry_rows))

    log.info("[Cerebras] Model: {} ({}) {}", model_short_name, model, _mod_tag(multimodal))
    log.info("[Cerebras] Output: {}", out_filename)

    price_in = model_cfg.get("price_in", 0)
    price_out = model_cfg.get("price_out", 0)

    total_elapsed_secs = 0.0
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_cost_usd = 0.0
    call_log_rows = []

    csv.field_size_limit(10 * 1024 * 1024)
    with open(IN_FILENAME, "r") as infile, open(tmp_filename, "w") as outfile:
        reader = csv.reader(infile, delimiter="\t", quoting=csv.QUOTE_NONE)
        for row_num, row in enumerate(reader):
            assert len(row) == 6, f"Expected 6 cols, got {len(row)} in row {row_num}"
            pdf_filename, _keys, _text_djvu2hocr, _text_tesseract411, _text_tesseractmarch2020, text_combined = row

            if retry_rows is not None and row_num not in retry_rows:
                outfile.write(prior_tsv_lines[row_num] + "\n")
                continue

            log.info("[Cerebras] Processing row {}: {}", row_num, pdf_filename)
            call_log_base = {
                "datetime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "provider": "Cerebras",
                "model_short_name": model_short_name,
                "model_full_name": model,
                "tier": model_cfg.get("tier", ""),
                "multimodal": multimodal,
                "row_num": row_num,
                "pdf_filename": pdf_filename,
            }
            try:
                result = llm_cerebras.call_llm(model_short_name, PROMPT_TEMPLATE, text_combined,
                                             max_ctx_tokens=max_ctx_tokens)
                fields = _parse_llm_response(result["text"])
            except Exception as e:
                error_msg = sanitize_error_message(str(e)).replace("\t", " ").replace("\n", " ")
                line = f"error={error_msg}"
                outfile.write(line + "\n")
                log.error("[Cerebras] -> ERROR: {}", error_msg[:120])
                call_log_rows.append({**call_log_base, "status": "error", "elapsed_secs": 0,
                                      "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0,
                                      "fields_extracted": 0, "error": error_msg[:500]})
                continue

            row_cost = (result["prompt_tokens"] * price_in + result["completion_tokens"] * price_out) / 1_000_000
            total_elapsed_secs += result["elapsed_secs"]
            total_prompt_tokens += result["prompt_tokens"]
            total_completion_tokens += result["completion_tokens"]
            total_cost_usd += row_cost

            line = _row_to_tsv_line(fields)
            outfile.write(line + "\n")

            if fields:
                log.info("  [Cerebras] -> {}  [{}s, ${:.6f}]", line[:100], result['elapsed_secs'], row_cost)
            else:
                log.warning("  [Cerebras] -> (no values extracted)  [{}s]", result['elapsed_secs'])

            call_log_rows.append({**call_log_base, "status": "ok" if fields else "empty",
                                  "elapsed_secs": result["elapsed_secs"],
                                  "prompt_tokens": result["prompt_tokens"],
                                  "completion_tokens": result["completion_tokens"],
                                  "cost_usd": round(row_cost, 6),
                                  "fields_extracted": len(fields),
                                  "error": ""})
        outfile.flush()

    with open(tmp_filename) as f:
        merged_lines = [line.rstrip("\n") for line in f]
    rows_with_values, rows_empty, field_counts = _cerebras_tsv_counts(merged_lines)

    prior_call_rows: list[dict] = []
    if retry_rows is not None:
        # A retry adds to the earlier run's spend and call history; it never replaces them.
        prior_call_rows = _matching_evidence_rows(CALL_LOG_FILENAME, "Cerebras", model_short_name)
        prior_stats = next(iter(_matching_evidence_rows(STATS_FILENAME, "Cerebras", model_short_name)), {})
        total_elapsed_secs += float(prior_stats.get("total_elapsed_secs") or 0)
        total_prompt_tokens += int(float(prior_stats.get("total_prompt_tokens") or 0))
        total_completion_tokens += int(float(prior_stats.get("total_completion_tokens") or 0))
        total_cost_usd += float(prior_stats.get("total_cost_usd") or 0)

    _print_summary("Cerebras", model_short_name, multimodal, rows_with_values, rows_empty, field_counts,
                   total_elapsed_secs, total_prompt_tokens, total_completion_tokens, total_cost_usd)
    stats_row = _stats_row("Cerebras", model_short_name, model_cfg, rows_with_values + rows_empty,
                           rows_with_values, rows_empty, field_counts, total_elapsed_secs, total_prompt_tokens,
                           total_completion_tokens, total_cost_usd)
    stats_fields = (["datetime", "provider", "model_short_name", "model_full_name", "tier", "multimodal",
                     "price_in", "price_out", "ctx", "total", "rows_with_values", "rows_empty",
                     "total_elapsed_secs", "total_prompt_tokens", "total_completion_tokens", "total_cost_usd",
                     "avg_secs_per_row", "avg_cost_per_row"] + ALL_FIELDS + ["batch_id"])
    _atomic_upsert_rows(CALL_LOG_FILENAME, CALL_LOG_FIELDS, "Cerebras", model_short_name,
                        prior_call_rows + call_log_rows)
    _atomic_upsert_rows(STATS_FILENAME, stats_fields, "Cerebras", model_short_name, [stats_row])
    if rows_with_values == 0:
        raise RuntimeError(f"[Cerebras] '{model_short_name}' produced no usable rows; preserved temporary output and stopped before scoring")
    os.replace(tmp_filename, out_filename)
    return "completed"



def _nebius_failed_row_indices(tsv_lines: list[str]) -> set[int]:
    # Row indices to retry: error line or blank line.
    return _sync_failed_row_indices(tsv_lines)


def _nebius_tsv_counts(tsv_lines: list[str]) -> tuple[int, int, dict[str, int]]:
    # Rows with values, empty rows, per-field fill counts.
    return _sync_tsv_counts(tsv_lines)


def _run_nebius(model_short_name, retry_failed=False):
    # Run extraction for one Nebius Token Factory model.
    # Returns status: 'completed', 'skipped', or 'failed'.
    model_cfg = NEBIUS_MODELS[model_short_name]
    model = model_cfg["model"]
    multimodal = model_cfg["multimodal"]
    max_ctx_tokens = model_cfg.get("ctx")
    safe_name = model_short_name.replace("/", "__")
    out_filename = f"data/playgroup_dev_extracted__nebius__{safe_name}.tsv"
    tmp_filename = out_filename + ".tmp"

    retry_rows = None  # None = call every row
    prior_tsv_lines: list[str] = []
    if os.path.exists(out_filename):
        if not retry_failed:
            log.warning("[Nebius] Skipping {} {}: {} already exists",
                        model_short_name, _mod_tag(multimodal), out_filename)
            return "skipped"
        with open(out_filename) as f:
            prior_tsv_lines = [line.rstrip("\n") for line in f]
        retry_rows = _nebius_failed_row_indices(prior_tsv_lines)
        if not retry_rows:
            log.info("[Nebius] Nothing to retry for {}: every row already has values", model_short_name)
            return "skipped"
        log.info("[Nebius] Retrying {} failed row(s) for {}: {}",
                 len(retry_rows), model_short_name, sorted(retry_rows))

    log.info("[Nebius] Model: {} ({}) {}", model_short_name, model, _mod_tag(multimodal))
    log.info("[Nebius] Output: {}", out_filename)

    price_in = model_cfg.get("price_in", 0)
    price_out = model_cfg.get("price_out", 0)

    total_elapsed_secs = 0.0
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_cost_usd = 0.0
    call_log_rows = []

    csv.field_size_limit(10 * 1024 * 1024)
    with open(IN_FILENAME, "r") as infile, open(tmp_filename, "w") as outfile:
        reader = csv.reader(infile, delimiter="\t", quoting=csv.QUOTE_NONE)
        for row_num, row in enumerate(reader):
            assert len(row) == 6, f"Expected 6 cols, got {len(row)} in row {row_num}"
            pdf_filename, _keys, _text_djvu2hocr, _text_tesseract411, _text_tesseractmarch2020, text_combined = row

            if retry_rows is not None and row_num not in retry_rows:
                outfile.write(prior_tsv_lines[row_num] + "\n")
                continue

            log.info("[Nebius] Processing row {}: {}", row_num, pdf_filename)
            call_log_base = {
                "datetime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "provider": "Nebius",
                "model_short_name": model_short_name,
                "model_full_name": model,
                "tier": model_cfg.get("tier", ""),
                "multimodal": multimodal,
                "row_num": row_num,
                "pdf_filename": pdf_filename,
            }
            try:
                result = llm_nebius.call_llm(model_short_name, PROMPT_TEMPLATE, text_combined,
                                             max_ctx_tokens=max_ctx_tokens)
                fields = _parse_llm_response(result["text"])
            except Exception as e:
                error_msg = sanitize_error_message(str(e)).replace("\t", " ").replace("\n", " ")
                line = f"error={error_msg}"
                outfile.write(line + "\n")
                log.error("[Nebius] -> ERROR: {}", error_msg[:120])
                call_log_rows.append({**call_log_base, "status": "error", "elapsed_secs": 0,
                                      "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0,
                                      "fields_extracted": 0, "error": error_msg[:500]})
                continue

            row_cost = (result["prompt_tokens"] * price_in + result["completion_tokens"] * price_out) / 1_000_000
            total_elapsed_secs += result["elapsed_secs"]
            total_prompt_tokens += result["prompt_tokens"]
            total_completion_tokens += result["completion_tokens"]
            total_cost_usd += row_cost

            line = _row_to_tsv_line(fields)
            outfile.write(line + "\n")

            if fields:
                log.info("  [Nebius] -> {}  [{}s, ${:.6f}]", line[:100], result['elapsed_secs'], row_cost)
            else:
                log.warning("  [Nebius] -> (no values extracted)  [{}s]", result['elapsed_secs'])

            call_log_rows.append({**call_log_base, "status": "ok" if fields else "empty",
                                  "elapsed_secs": result["elapsed_secs"],
                                  "prompt_tokens": result["prompt_tokens"],
                                  "completion_tokens": result["completion_tokens"],
                                  "cost_usd": round(row_cost, 6),
                                  "fields_extracted": len(fields),
                                  "error": ""})
        outfile.flush()

    with open(tmp_filename) as f:
        merged_lines = [line.rstrip("\n") for line in f]
    rows_with_values, rows_empty, field_counts = _nebius_tsv_counts(merged_lines)

    prior_call_rows: list[dict] = []
    if retry_rows is not None:
        prior_call_rows = _matching_evidence_rows(CALL_LOG_FILENAME, "Nebius", model_short_name)
        prior_stats = next(iter(_matching_evidence_rows(STATS_FILENAME, "Nebius", model_short_name)), {})
        total_elapsed_secs += float(prior_stats.get("total_elapsed_secs") or 0)
        total_prompt_tokens += int(float(prior_stats.get("total_prompt_tokens") or 0))
        total_completion_tokens += int(float(prior_stats.get("total_completion_tokens") or 0))
        total_cost_usd += float(prior_stats.get("total_cost_usd") or 0)

    _print_summary("Nebius", model_short_name, multimodal, rows_with_values, rows_empty, field_counts,
                   total_elapsed_secs, total_prompt_tokens, total_completion_tokens, total_cost_usd)
    stats_row = _stats_row("Nebius", model_short_name, model_cfg, rows_with_values + rows_empty,
                           rows_with_values, rows_empty, field_counts, total_elapsed_secs, total_prompt_tokens,
                           total_completion_tokens, total_cost_usd)
    stats_fields = (["datetime", "provider", "model_short_name", "model_full_name", "tier", "multimodal",
                     "price_in", "price_out", "ctx", "total", "rows_with_values", "rows_empty",
                     "total_elapsed_secs", "total_prompt_tokens", "total_completion_tokens", "total_cost_usd",
                     "avg_secs_per_row", "avg_cost_per_row"] + ALL_FIELDS + ["batch_id"])
    _atomic_upsert_rows(CALL_LOG_FILENAME, CALL_LOG_FIELDS, "Nebius", model_short_name,
                        prior_call_rows + call_log_rows)
    _atomic_upsert_rows(STATS_FILENAME, stats_fields, "Nebius", model_short_name, [stats_row])
    if rows_with_values == 0:
        raise RuntimeError(
            f"[Nebius] '{model_short_name}' produced no usable rows; "
            "preserved temporary output and stopped before scoring"
        )
    os.replace(tmp_filename, out_filename)
    return "completed"


# ═══════════════════════════════════════════════════════════════════
#  Fireworks backend (direct API, synchronous per-row — mirrors Google)
# ═══════════════════════════════════════════════════════════════════

def _run_fireworks(model_short_name, retry_failed=False):
    """Run extraction for one Fireworks model. Returns status: 'completed', 'skipped', or 'failed'.

    With retry_failed=True and an existing TSV, only error/blank rows are re-called; good rows are kept.
    """
    model_cfg = FIREWORKS_MODELS[model_short_name]
    model = model_cfg["model"]
    multimodal = model_cfg["multimodal"]
    max_ctx_tokens = model_cfg.get("ctx")
    safe_name = model_short_name.replace("/", "__")
    out_filename = f"data/playgroup_dev_extracted__fireworks__{safe_name}.tsv"
    tmp_filename = out_filename + ".tmp"

    retry_rows = None
    prior_tsv_lines: list[str] = []
    if os.path.exists(out_filename):
        status, retry_rows, prior_tsv_lines = _sync_retry_state(
            out_filename, retry_failed, "Fireworks", model_short_name
        )
        if status == "skipped":
            if not retry_failed:
                log.warning("[Fireworks] Skipping {} {}: {} already exists",
                            model_short_name, _mod_tag(multimodal), out_filename)
            return "skipped"

    log.info("[Fireworks] Model: {} ({}) {}", model_short_name, model, _mod_tag(multimodal))
    log.info("[Fireworks] Output: {}", out_filename)

    price_in = model_cfg.get("price_in", 0)
    price_out = model_cfg.get("price_out", 0)

    rows_with_values = 0
    rows_empty = 0
    field_counts = {}
    total_elapsed_secs = 0.0
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_cost_usd = 0.0
    call_log_rows = []

    csv.field_size_limit(10 * 1024 * 1024)
    with open(IN_FILENAME, "r") as infile, open(tmp_filename, "w") as outfile:
        reader = csv.reader(infile, delimiter="\t", quoting=csv.QUOTE_NONE)
        for row_num, row in enumerate(reader):
            assert len(row) == 6, f"Expected 6 cols, got {len(row)} in row {row_num}"
            pdf_filename, _keys, _text_djvu2hocr, _text_tesseract411, _text_tesseractmarch2020, text_combined = row

            if retry_rows is not None and row_num not in retry_rows:
                outfile.write(prior_tsv_lines[row_num] + "\n")
                continue

            log.info("[Fireworks] Processing row {}: {}", row_num, pdf_filename)
            call_log_base = {
                "datetime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "provider": "Fireworks",
                "model_short_name": model_short_name,
                "model_full_name": model,
                "tier": model_cfg.get("tier", ""),
                "multimodal": multimodal,
                "row_num": row_num,
                "pdf_filename": pdf_filename,
            }
            try:
                result = llm_fireworks.call_llm(model_short_name, PROMPT_TEMPLATE, text_combined,
                                               max_ctx_tokens=max_ctx_tokens)
                fields = _parse_llm_response(result["text"])
            except Exception as e:
                error_msg = sanitize_error_message(str(e)).replace("\t", " ").replace("\n", " ")
                line = f"error={error_msg}"
                outfile.write(line + "\n")
                rows_empty += 1
                log.error("[Fireworks] -> ERROR: {}", error_msg[:120])
                call_log_rows.append({**call_log_base, "status": "error", "elapsed_secs": 0,
                                      "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0,
                                      "fields_extracted": 0, "error": error_msg[:500]})
                continue

            row_cost = (result["prompt_tokens"] * price_in + result["completion_tokens"] * price_out) / 1_000_000
            total_elapsed_secs += result["elapsed_secs"]
            total_prompt_tokens += result["prompt_tokens"]
            total_completion_tokens += result["completion_tokens"]
            total_cost_usd += row_cost

            line = _row_to_tsv_line(fields)
            outfile.write(line + "\n")

            if fields:
                rows_with_values += 1
                log.info("  [Fireworks] -> {}  [{}s, ${:.6f}]", line[:100], result['elapsed_secs'], row_cost)
                for key in fields:
                    field_counts[key] = field_counts.get(key, 0) + 1
            else:
                rows_empty += 1
                log.warning("  [Fireworks] -> (no values extracted)  [{}s]", result['elapsed_secs'])

            call_log_rows.append({**call_log_base, "status": "ok" if fields else "empty",
                                  "elapsed_secs": result["elapsed_secs"],
                                  "prompt_tokens": result["prompt_tokens"],
                                  "completion_tokens": result["completion_tokens"],
                                  "cost_usd": round(row_cost, 6),
                                  "fields_extracted": len(fields),
                                  "error": ""})
        outfile.flush()

    if retry_rows is not None:
        with open(tmp_filename) as f:
            merged_lines = [line.rstrip("\n") for line in f]
        rows_with_values, rows_empty, field_counts = _sync_tsv_counts(merged_lines)
        call_log_rows, total_elapsed_secs, total_prompt_tokens, total_completion_tokens, total_cost_usd = (
            _extend_sync_retry_totals(
                "Fireworks", model_short_name, retry_rows, call_log_rows,
                total_elapsed_secs, total_prompt_tokens, total_completion_tokens, total_cost_usd,
            )
        )

    _print_summary("Fireworks", model_short_name, multimodal, rows_with_values, rows_empty, field_counts,
                   total_elapsed_secs, total_prompt_tokens, total_completion_tokens, total_cost_usd)
    stats_row = _stats_row("Fireworks", model_short_name, model_cfg, rows_with_values + rows_empty,
                           rows_with_values, rows_empty, field_counts, total_elapsed_secs, total_prompt_tokens,
                           total_completion_tokens, total_cost_usd)
    stats_fields = (["datetime", "provider", "model_short_name", "model_full_name", "tier", "multimodal",
                     "price_in", "price_out", "ctx", "total", "rows_with_values", "rows_empty",
                     "total_elapsed_secs", "total_prompt_tokens", "total_completion_tokens", "total_cost_usd",
                     "avg_secs_per_row", "avg_cost_per_row"] + ALL_FIELDS + ["batch_id"])
    _atomic_upsert_rows(CALL_LOG_FILENAME, CALL_LOG_FIELDS, "Fireworks", model_short_name, call_log_rows)
    _atomic_upsert_rows(STATS_FILENAME, stats_fields, "Fireworks", model_short_name, [stats_row])
    all_errors = all(row["status"] == "error" for row in call_log_rows)
    with open(tmp_filename) as f:
        all_error_lines = all(line.startswith("error=") for line in f)
    if rows_with_values == 0 or all_errors or all_error_lines:
        raise RuntimeError(f"[Fireworks] '{model_short_name}' produced no usable rows; preserved temporary output and stopped before scoring")
    os.replace(tmp_filename, out_filename)
    return "completed"


# ═══════════════════════════════════════════════════════════════════
#  Doubleword backend (batch API with checkpoint/resume support)
#  Two-phase: submit all models first, then poll all until complete.
# ═══════════════════════════════════════════════════════════════════

DOUBLEWORD_POLL_INTERVAL = 10  # seconds between poll cycles
V7_POLL_INTERVAL = 5  # V7 entity polling (lighter than DW batch file generation)

_pending_progress = {}  # model_short_name -> "X/Y" — last-known progress for models still polling when interrupted


_PROMPT_OVERHEAD_TOKENS = 500   # system + user prompt template + JSON response budget
_CHARS_PER_TOKEN = 3            # conservative for whitespace-heavy OCR text


def _truncate_rows_to_ctx(rows, model_cfg) -> list:
    """Return rows with text_combined truncated to fit within the model's context window.

    Uses a conservative 3 chars/token estimate (OCR text has lots of whitespace).
    Logs a warning for each row that gets truncated.
    """
    ctx = model_cfg.get("ctx", 262_000)
    max_chars = (ctx - _PROMPT_OVERHEAD_TOKENS) * _CHARS_PER_TOKEN
    model_name = model_cfg.get("model", "?")
    truncated = []
    for row_num, pdf_filename, text_combined in rows:
        if len(text_combined) > max_chars:
            log.warning(
                "[Ctx] Truncating row {} ({}) for {}: {} chars → {} (ctx={:,})",
                row_num, pdf_filename, model_name,
                len(text_combined), max_chars, ctx,
            )
            truncated.append((row_num, pdf_filename, text_combined[:max_chars]))
        else:
            truncated.append((row_num, pdf_filename, text_combined))
    return truncated


def _dw_submit_rows(rows, model_cfg):
    """Rows for Doubleword submit_batch: OCR models skip text truncation (they receive images)."""
    if model_cfg.get("ocr"):
        return rows
    return _truncate_rows_to_ctx(rows, model_cfg)


def _v7_submit_rows(rows, model_cfg):
    """Rows passed to V7 submit_batch: PDF path skips OCR truncation (multimodal)."""
    if model_cfg.get("multimodal"):
        return rows
    return _truncate_rows_to_ctx(rows, model_cfg)


def _resolve_v7_agent_template_cli_path(path: str) -> str:
    """Match llm_v7._resolve_template_path: cwd-relative names resolve against this repo root."""
    p = path.strip()
    if os.path.isabs(p):
        return p
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), p)


def _v7_model_cfg_for_run(model_short_name: str, agent_template_json_override: str | None) -> dict:
    cfg = dict(V7_MODELS[model_short_name])
    # Only a non-empty path overrides — empty string used to mean "clear" would wipe registry
    # agent_template_json and force legacy multimodal + document-text (wrong for Go Agent v2).
    if agent_template_json_override is not None and str(agent_template_json_override).strip():
        cfg["agent_template_json"] = str(agent_template_json_override).strip()
    return cfg


def _v7_sync_templates_when_all_v7(
    v7_models: list[str], agent_template_override: str | None
) -> None:
    """``--all-v7`` only: refresh each distinct ``agent_template_json`` from the V7 API (idempotent).

    Writes e.g. ``v7_go_agent_v2_template.json`` before submit so Go Agent v2 runs do not require a
    pre-checked-in export. Per-PDF property gaps are handled in ``llm_v7`` (preflight + optional auto-ensure).
    """
    import providers.v7.sync as sync_tpl

    seen: set[str] = set()
    for model_short_name in v7_models:
        cfg = _v7_model_cfg_for_run(model_short_name, agent_template_override)
        rel = cfg.get("agent_template_json")
        if not rel:
            continue
        out = _resolve_v7_agent_template_cli_path(str(rel))
        if out in seen:
            continue
        seen.add(out)
        changed = sync_tpl.sync_v7_go_agent_template_to_path(out, validate_parse=True)
        import providers.v7.client as llm_v7

        llm_v7.invalidate_go_agent_template_cache(out)
        log.info(
            "[V7] --all-v7: synced agent template {} ({})",
            out,
            "wrote or updated" if changed else "unchanged",
        )


def _log_v7_skipped_marked_unavailable(model_short_name: str, reason: str, model_cfg: dict) -> None:
    """Log expanded context when a model is skipped because it is listed in .v7_unavailable_models.json."""
    import providers.v7.client as llm_v7

    log.warning("[V7] Skipping {} — marked unavailable: {}", model_short_name, reason)
    try:
        ctx = llm_v7.resolved_v7_settings_for_log(model_cfg)
        log.warning("[V7]   Resolved settings (no secrets):\n{}", json.dumps(ctx, indent=2, default=str))
    except Exception as e:
        log.warning("[V7]   (could not build settings snapshot: {})", e)
    for hint in llm_v7.hints_for_v7_unavailable_reason(model_short_name, reason, model_cfg):
        log.warning("[V7]   Hint: {}", hint)


def _load_input_rows():
    """Load all input rows from the TSV. Returns list of (row_num, pdf_filename, text_combined)."""
    csv.field_size_limit(10 * 1024 * 1024)
    rows = []
    with open(IN_FILENAME, "r") as infile:
        reader = csv.reader(infile, delimiter="\t", quoting=csv.QUOTE_NONE)
        for row_num, row in enumerate(reader):
            assert len(row) == 6, f"Expected 6 cols, got {len(row)} in row {row_num}"
            rows.append((row_num, row[0], row[5]))
    return rows


def _write_doubleword_results(model_short_name, results, rows, elapsed_secs, batch_id=""):
    """Write batch results to TSV, per-row call logs, and model stats.

    Uses atomic write (temp file + rename) so a partial file is never left behind on cancel.
    Also saves a failed-rows manifest so --retry-failed can re-submit only the failed row indices.
    """
    model_cfg = DOUBLEWORD_MODELS[model_short_name]
    model = model_cfg["model"]
    multimodal = model_cfg["multimodal"]
    price_in = model_cfg.get("price_in", 0)
    price_out = model_cfg.get("price_out", 0)
    out_filename = f"data/playgroup_dev_extracted__doubleword__{model_short_name}.tsv"
    tmp_filename = out_filename + ".tmp"

    rows_with_values = 0
    rows_empty = 0
    rows_error = 0
    field_counts = {}
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_cost_usd = 0.0

    with open(tmp_filename, "w") as outfile:
        for row_num, pdf_filename, _text in rows:
            result = results.get(row_num)
            call_log_base = {
                "datetime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "provider": "Doubleword",
                "model_short_name": model_short_name,
                "model_full_name": model,
                "tier": model_cfg.get("tier", ""),
                "multimodal": multimodal,
                "row_num": row_num,
                "pdf_filename": pdf_filename,
            }

            if result is None or "error" in result:
                error_msg = result["error"][:500] if result else "No result returned"
                outfile.write(f"error={error_msg}\n")
                rows_empty += 1
                rows_error += 1
                log.error("  [Doubleword] {} row {} -> ERROR: {}", model_short_name, row_num, error_msg[:200])
                _append_call_log({**call_log_base, "status": "error", "elapsed_secs": 0,
                                  "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0,
                                  "fields_extracted": 0, "error": error_msg[:500]})
                continue

            fields = _parse_llm_response(result["text"])
            line = _row_to_tsv_line(fields)
            outfile.write(line + "\n")

            prompt_tokens = result.get("prompt_tokens", 0)
            completion_tokens = result.get("completion_tokens", 0)
            row_cost = (prompt_tokens * price_in + completion_tokens * price_out) / 1_000_000
            total_prompt_tokens += prompt_tokens
            total_completion_tokens += completion_tokens
            total_cost_usd += row_cost

            if fields:
                rows_with_values += 1
                log.info("  [Doubleword] {} row {} -> {}  [${:.6f}]", model_short_name, row_num, line[:100], row_cost)
                for key in fields:
                    field_counts[key] = field_counts.get(key, 0) + 1
            else:
                rows_empty += 1
                log.warning("  [Doubleword] {} row {} -> (no values extracted)", model_short_name, row_num)

            _append_call_log({**call_log_base, "status": "ok" if fields else "empty",
                              "elapsed_secs": 0, "prompt_tokens": prompt_tokens,
                              "completion_tokens": completion_tokens,
                              "cost_usd": round(row_cost, 6),
                              "fields_extracted": len(fields), "error": ""})

    os.replace(tmp_filename, out_filename)

    _print_summary("Doubleword", model_short_name, multimodal, rows_with_values, rows_empty, field_counts,
                   elapsed_secs, total_prompt_tokens, total_completion_tokens, total_cost_usd,
                   rows_error=rows_error)
    _append_stats("Doubleword", model_short_name, model_cfg,
                  rows_with_values + rows_empty, rows_with_values, rows_empty, field_counts,
                  elapsed_secs, total_prompt_tokens, total_completion_tokens, total_cost_usd,
                  batch_id=batch_id)

    # ── Failed rows manifest ────────────────────────────────────────
    import providers.doubleword.client as llm_doubleword
    failed_row_nums = [
        row_num for row_num, _pdf, _text in rows
        if results.get(row_num) is None or "error" in results.get(row_num, {})
    ]
    if failed_row_nums:
        llm_doubleword.update_failed_rows_entry(model_short_name, failed_row_nums)
        # Cat A detection: ALL rows failed — likely model not available to this account
        if len(failed_row_nums) == len(rows):
            sample_error = (results.get(rows[0][0]) or {}).get("error", "")
            if any(kw in sample_error.lower() for kw in ("not configured", "not available")):
                log.warning("=" * 60)
                log.warning("[Doubleword] !! ALL {} rows for '{}' failed with: {}",
                            len(rows), model_short_name, sample_error[:200])
                log.warning("[Doubleword] !! This model may not be available on your account.")
                log.warning("[Doubleword] !! Consider setting 'deprecated': True for '{}' in config.",
                            model_short_name)
                log.warning("=" * 60)
            else:
                log.warning("[Doubleword] All {} rows failed for '{}' — check errors above.",
                            len(rows), model_short_name)
    else:
        llm_doubleword.remove_failed_rows_entry(model_short_name)


def _write_v7_results(model_short_name, results, rows, elapsed_secs, batch_id=""):
    """Write V7 entity results to TSV, per-row call logs, and model stats (mirrors _write_doubleword_results)."""
    import providers.v7.client as llm_v7

    model_cfg = V7_MODELS[model_short_name]
    model = model_cfg["model"]
    multimodal = model_cfg["multimodal"]
    price_in = model_cfg.get("price_in", 0)
    price_out = model_cfg.get("price_out", 0)
    safe_name = model_short_name.replace("/", "__")
    out_filename = f"data/playgroup_dev_extracted__v7__{safe_name}.tsv"
    tmp_filename = out_filename + ".tmp"

    rows_with_values = 0
    rows_empty = 0
    rows_error = 0
    field_counts = {}
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_cost_usd = 0.0

    with open(tmp_filename, "w") as outfile:
        for row_num, pdf_filename, _text in rows:
            result = results.get(row_num)
            call_log_base = {
                "datetime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "provider": "V7",
                "model_short_name": model_short_name,
                "model_full_name": model,
                "tier": model_cfg.get("tier", ""),
                "multimodal": multimodal,
                "row_num": row_num,
                "pdf_filename": pdf_filename,
            }

            if result is None or "error" in result:
                error_msg = (result or {}).get("error", "No result returned")[:500]
                outfile.write(f"error={error_msg}\n")
                rows_empty += 1
                rows_error += 1
                log.error("  [V7] {} row {} -> ERROR: {}", model_short_name, row_num, error_msg[:200])
                _append_call_log({**call_log_base, "status": "error", "elapsed_secs": 0,
                                  "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0,
                                  "fields_extracted": 0, "error": error_msg[:500]})
                continue

            fields = _parse_llm_response(result["text"])
            line = _row_to_tsv_line(fields)
            outfile.write(line + "\n")

            prompt_tokens = result.get("prompt_tokens", 0)
            completion_tokens = result.get("completion_tokens", 0)
            row_cost = (prompt_tokens * price_in + completion_tokens * price_out) / 1_000_000
            total_prompt_tokens += prompt_tokens
            total_completion_tokens += completion_tokens
            total_cost_usd += row_cost

            if fields:
                rows_with_values += 1
                log.info("  [V7] {} row {} -> {}  [${:.6f}]", model_short_name, row_num, line[:100], row_cost)
                for key in fields:
                    field_counts[key] = field_counts.get(key, 0) + 1
            else:
                rows_empty += 1
                log.warning("  [V7] {} row {} -> (no values extracted)", model_short_name, row_num)

            _append_call_log({**call_log_base, "status": "ok" if fields else "empty",
                              "elapsed_secs": 0, "prompt_tokens": prompt_tokens,
                              "completion_tokens": completion_tokens,
                              "cost_usd": round(row_cost, 6),
                              "fields_extracted": len(fields), "error": ""})

    os.replace(tmp_filename, out_filename)

    _print_summary("V7", model_short_name, multimodal, rows_with_values, rows_empty, field_counts,
                   elapsed_secs, total_prompt_tokens, total_completion_tokens, total_cost_usd,
                   rows_error=rows_error)
    _append_stats("V7", model_short_name, model_cfg,
                  rows_with_values + rows_empty, rows_with_values, rows_empty, field_counts,
                  elapsed_secs, total_prompt_tokens, total_completion_tokens, total_cost_usd,
                  batch_id=batch_id)

    failed_row_nums = [
        row_num for row_num, _pdf, _text in rows
        if results.get(row_num) is None or "error" in results.get(row_num, {})
    ]
    if failed_row_nums:
        llm_v7.update_failed_rows_entry(model_short_name, failed_row_nums)
        if len(failed_row_nums) == len(rows):
            sample_error = (results.get(rows[0][0]) or {}).get("error", "")
            log.warning("[V7] All {} rows failed for '{}' — sample: {}", len(rows), model_short_name, sample_error[:200])
    else:
        llm_v7.remove_failed_rows_entry(model_short_name)


def _merge_doubleword_results(model_short_name, new_results, rows):
    """Merge retry results into an existing output TSV for a Doubleword model.

    Reads the existing file (one line per row, positional), replaces lines for
    the retried row_nums with recomputed values, then writes back atomically.
    Updates the failed-rows manifest: removes rows that now succeed, keeps still-failing ones.

    Returns (rows_fixed, still_failed) counts.
    """
    import providers.doubleword.client as llm_doubleword

    model_cfg = DOUBLEWORD_MODELS[model_short_name]
    model = model_cfg["model"]
    multimodal = model_cfg["multimodal"]
    price_in = model_cfg.get("price_in", 0)
    price_out = model_cfg.get("price_out", 0)
    out_filename = f"data/playgroup_dev_extracted__doubleword__{model_short_name}.tsv"
    tmp_filename = out_filename + ".tmp"

    with open(out_filename) as f:
        lines = f.read().splitlines()

    rows_fixed = 0
    still_failed = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    for row_num, pdf_filename, _text in rows:
        if row_num not in new_results:
            continue
        result = new_results[row_num]
        call_log_base = {
            "datetime": now,
            "provider": "Doubleword",
            "model_short_name": model_short_name,
            "model_full_name": model,
            "tier": model_cfg.get("tier", ""),
            "multimodal": multimodal,
            "row_num": row_num,
            "pdf_filename": pdf_filename,
        }
        if "error" in result:
            error_msg = result["error"][:500]
            lines[row_num] = f"error={error_msg}"
            still_failed.append(row_num)
            log.error("  [Doubleword] {} row {} retry -> ERROR: {}", model_short_name, row_num, error_msg[:200])
            _append_call_log({**call_log_base, "status": "error", "elapsed_secs": 0,
                              "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0,
                              "fields_extracted": 0, "error": error_msg})
        else:
            fields = _parse_llm_response(result["text"])
            line = _row_to_tsv_line(fields)
            lines[row_num] = line
            prompt_tokens = result.get("prompt_tokens", 0)
            completion_tokens = result.get("completion_tokens", 0)
            row_cost = (prompt_tokens * price_in + completion_tokens * price_out) / 1_000_000
            status = "ok" if fields else "empty"
            if fields:
                rows_fixed += 1
                log.info("  [Doubleword] {} row {} FIXED -> {}  [${:.6f}]",
                         model_short_name, row_num, line[:100], row_cost)
            else:
                still_failed.append(row_num)
                log.warning("  [Doubleword] {} row {} retry: still no values extracted", model_short_name, row_num)
            _append_call_log({**call_log_base, "status": status, "elapsed_secs": 0,
                              "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                              "cost_usd": round(row_cost, 6), "fields_extracted": len(fields), "error": ""})

    with open(tmp_filename, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp_filename, out_filename)

    # Update manifest
    if still_failed:
        llm_doubleword.update_failed_rows_entry(model_short_name, still_failed)
    else:
        llm_doubleword.remove_failed_rows_entry(model_short_name)

    log.info("[Doubleword] {} retry: {} row(s) fixed, {} still failing",
             model_short_name, rows_fixed, len(still_failed))
    return rows_fixed, len(still_failed)


def _merge_v7_results(model_short_name, new_results, rows):
    """Merge V7 retry results into an existing output TSV (same positional contract as Doubleword)."""
    import providers.v7.client as llm_v7

    model_cfg = V7_MODELS[model_short_name]
    model = model_cfg["model"]
    multimodal = model_cfg["multimodal"]
    price_in = model_cfg.get("price_in", 0)
    price_out = model_cfg.get("price_out", 0)
    safe_name = model_short_name.replace("/", "__")
    out_filename = f"data/playgroup_dev_extracted__v7__{safe_name}.tsv"
    tmp_filename = out_filename + ".tmp"

    with open(out_filename) as f:
        lines = f.read().splitlines()

    rows_fixed = 0
    still_failed = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    for row_num, pdf_filename, _text in rows:
        if row_num not in new_results:
            continue
        result = new_results[row_num]
        call_log_base = {
            "datetime": now,
            "provider": "V7",
            "model_short_name": model_short_name,
            "model_full_name": model,
            "tier": model_cfg.get("tier", ""),
            "multimodal": multimodal,
            "row_num": row_num,
            "pdf_filename": pdf_filename,
        }
        if "error" in result:
            error_msg = result["error"][:500]
            lines[row_num] = f"error={error_msg}"
            still_failed.append(row_num)
            log.error("  [V7] {} row {} retry -> ERROR: {}", model_short_name, row_num, error_msg[:200])
            _append_call_log({**call_log_base, "status": "error", "elapsed_secs": 0,
                              "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0,
                              "fields_extracted": 0, "error": error_msg})
        else:
            fields = _parse_llm_response(result["text"])
            line = _row_to_tsv_line(fields)
            lines[row_num] = line
            prompt_tokens = result.get("prompt_tokens", 0)
            completion_tokens = result.get("completion_tokens", 0)
            row_cost = (prompt_tokens * price_in + completion_tokens * price_out) / 1_000_000
            status = "ok" if fields else "empty"
            if fields:
                rows_fixed += 1
                log.info("  [V7] {} row {} FIXED -> {}  [${:.6f}]",
                         model_short_name, row_num, line[:100], row_cost)
            else:
                still_failed.append(row_num)
                log.warning("  [V7] {} row {} retry: still no values extracted", model_short_name, row_num)
            _append_call_log({**call_log_base, "status": status, "elapsed_secs": 0,
                              "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                              "cost_usd": round(row_cost, 6), "fields_extracted": len(fields), "error": ""})

    with open(tmp_filename, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp_filename, out_filename)

    if still_failed:
        llm_v7.update_failed_rows_entry(model_short_name, still_failed)
    else:
        llm_v7.remove_failed_rows_entry(model_short_name)

    log.info("[V7] {} retry: {} row(s) fixed, {} still failing",
             model_short_name, rows_fixed, len(still_failed))
    return rows_fixed, len(still_failed)


async def _retry_failed_rows_doubleword(models_to_retry, completion_window="1h"):
    """Re-submit only the failed rows from previous DW batch runs, then merge into existing TSVs.

    Reads the failed-rows manifest to determine which row indices to re-submit for each model.
    Polls the new mini-batches, then merges results back into the existing output TSV positionally.

    Returns dict of {model_short_name: status} where status is 'fixed', 'partial', 'still_failed', or 'skipped'.
    """
    import time
    import providers.doubleword.client as llm_doubleword

    all_rows = _load_input_rows()
    failed_manifest = llm_doubleword.load_failed_rows()
    client = llm_doubleword.create_client()
    statuses = {}

    # Filter to models that actually have failed rows recorded
    pending = {}       # model_short_name -> batch_id
    submitted_at = {}
    row_subsets = {}   # model_short_name -> list of (row_num, pdf, text) for failed rows only

    unavailable = llm_doubleword.load_unavailable_models()

    for model_short_name in models_to_retry:
        if model_short_name not in DOUBLEWORD_MODELS:
            log.warning("[Retry] '{}' not in Doubleword models, skipping", model_short_name)
            statuses[model_short_name] = "skipped"
            continue

        if model_short_name in unavailable:
            log.warning("[Retry] Skipping '{}' — marked unavailable: {}", model_short_name, unavailable[model_short_name])
            statuses[model_short_name] = "skipped"
            continue

        failed_row_nums = failed_manifest.get(model_short_name)
        if not failed_row_nums:
            log.info("[Retry] No failed rows recorded for '{}', skipping", model_short_name)
            statuses[model_short_name] = "skipped"
            continue

        out_filename = f"data/playgroup_dev_extracted__doubleword__{model_short_name}.tsv"
        if not os.path.exists(out_filename):
            log.warning("[Retry] No existing output for '{}' — run normally first", model_short_name)
            statuses[model_short_name] = "skipped"
            continue

        failed_set = set(failed_row_nums)
        subset = [(rn, pdf, text) for rn, pdf, text in all_rows if rn in failed_set]
        row_subsets[model_short_name] = subset

        model_cfg = DOUBLEWORD_MODELS[model_short_name]
        log.info("[Retry] Submitting {} failed row(s) for '{}' ({}) window={}",
                 len(subset), model_short_name, model_cfg["model"], completion_window)

        try:
            batch_id = await llm_doubleword.submit_batch(
                client, model_short_name, model_cfg["model"],
                PROMPT_TEMPLATE, _dw_submit_rows(subset, model_cfg), completion_window,
                extra_params=model_cfg.get("extra_params"),
                model_cfg=model_cfg,
            )
        except Exception as e:
            reason = str(e)
            log.error("[Retry] Failed to submit batch for '{}': {} — skipping", model_short_name, reason)
            llm_doubleword.mark_model_unavailable(model_short_name, reason)
            statuses[model_short_name] = "skipped"
            continue
        log.info("[Retry] Submitted {}: batch {}", model_short_name, batch_id)
        pending[model_short_name] = batch_id
        submitted_at[model_short_name] = time.time()

    if not pending:
        log.info("[Retry] Nothing to retry")
        await client.close()
        return statuses

    # Poll loop — same pattern as _run_all_doubleword
    log.info("[Retry] Polling {} batch(es)... (Ctrl-C to stop gracefully)", len(pending))
    interrupted = False
    last_counts = {}
    try:
        while pending:
            await asyncio.sleep(DOUBLEWORD_POLL_INTERVAL)
            done = []
            poll_summary = []

            for model_short_name, batch_id in pending.items():
                try:
                    status, output_file_id, error_file_id, counts = await llm_doubleword.poll_batch(client, batch_id)
                except Exception as e:
                    log.error("[Retry][{}] Poll error: {}", model_short_name, e)
                    poll_summary.append(f"{model_short_name}:error")
                    continue

                last_counts[model_short_name] = f"{counts['completed']}/{counts['total']}"
                poll_summary.append(f"{model_short_name}: {counts['completed']}/{counts['total']}")

                if status == "completed":
                    new_results = await llm_doubleword.download_results(client, output_file_id)
                    if error_file_id:
                        pre_errors = await llm_doubleword.download_error_file(client, error_file_id)
                        if pre_errors:
                            log.warning("[Retry][{}] {} row(s) still rejected before processing:",
                                        model_short_name, len(pre_errors))
                            for rn, emsg in sorted(pre_errors.items()):
                                log.warning("  row {}: {}", rn, emsg[:200])
                            for rn, emsg in pre_errors.items():
                                if rn not in new_results:
                                    new_results[rn] = {"error": emsg}
                            import providers.doubleword.sync as _sync
                            for emsg in pre_errors.values():
                                detected_ctx = _sync.extract_ctx_from_error(emsg)
                                if detected_ctx:
                                    cfg_ctx = DOUBLEWORD_MODELS[model_short_name].get("ctx", 0)
                                    if detected_ctx != cfg_ctx:
                                        log.warning("[Retry][{}] DW reports actual ctx: {:,} "
                                                    "(config has {:,}) — auto-correcting",
                                                    model_short_name, detected_ctx, cfg_ctx)
                                        _sync.update_model_ctx(model_short_name, detected_ctx)
                                    break
                    retry_model_cfg = DOUBLEWORD_MODELS[model_short_name]
                    if retry_model_cfg.get("two_step_ocr") and retry_model_cfg.get("ocr_extract_model"):
                        extract_key = retry_model_cfg["ocr_extract_model"]
                        extract_model_cfg = DOUBLEWORD_MODELS[extract_key]
                        log.info("[Retry][{}] two_step_ocr: submitting step-2 extraction via {}…",
                                 model_short_name, extract_key)
                        try:
                            step2_batch_id = await llm_doubleword.submit_text_extraction_batch(
                                client, f"{model_short_name}::step2", extract_model_cfg["model"],
                                new_results, row_subsets[model_short_name], PROMPT_TEMPLATE,
                                completion_window=completion_window,
                                extra_params=extract_model_cfg.get("extra_params"),
                            )
                            s2_status, s2_out_fid, s2_err_fid, _ = await llm_doubleword.poll_until_complete(
                                client, step2_batch_id, model_short_name, poll_interval=DOUBLEWORD_POLL_INTERVAL,
                            )
                            if s2_status == "completed" and s2_out_fid:
                                new_results = await llm_doubleword.download_results(client, s2_out_fid)
                                if s2_err_fid:
                                    s2_pre_errs = await llm_doubleword.download_error_file(client, s2_err_fid)
                                    for rn, emsg in s2_pre_errs.items():
                                        if rn not in new_results:
                                            new_results[rn] = {"error": emsg}
                            else:
                                log.error("[Retry][{}] step-2 batch {}: {}", model_short_name, step2_batch_id, s2_status)
                        except Exception as s2_e:
                            log.error("[Retry][{}] step-2 extraction failed: {}", model_short_name, s2_e)
                    rows_fixed, still_failed = _merge_doubleword_results(
                        model_short_name, new_results, row_subsets[model_short_name]
                    )
                    llm_doubleword.remove_checkpoint_entry(model_short_name)
                    done.append(model_short_name)
                    if still_failed == 0:
                        statuses[model_short_name] = "fixed"
                    elif rows_fixed > 0:
                        statuses[model_short_name] = "partial"
                    else:
                        statuses[model_short_name] = "still_failed"
                    log.info("[Retry][{}] Batch done → https://app.doubleword.ai/batches/{}", model_short_name, batch_id)
                elif status in ("failed", "expired", "cancelled"):
                    if status == "expired":
                        log.error("[Retry][{}] Batch expired — consider --completion-window 24h",
                                  model_short_name)
                    elif status == "failed":
                        log.error("[Retry][{}] Batch failed (DW server-side) — try again",
                                  model_short_name)
                    else:
                        log.error("[Retry][{}] Batch cancelled", model_short_name)
                    if error_file_id:
                        pre_errors = await llm_doubleword.download_error_file(client, error_file_id)
                        if pre_errors:
                            log.error("[Retry][{}] {} row(s) in DW error file:",
                                      model_short_name, len(pre_errors))
                            for rn, emsg in sorted(pre_errors.items()):
                                log.error("  row {}: {}", rn, str(emsg)[:200])
                    llm_doubleword.remove_checkpoint_entry(model_short_name)
                    done.append(model_short_name)
                    statuses[model_short_name] = status
                    log.error("[Retry][{}] Batch {} → https://app.doubleword.ai/batches/{}", model_short_name, status, batch_id)

            for m in done:
                del pending[m]

            remaining = len(pending)
            log.debug("[Retry] {} pending  |  {}", remaining, "  ".join(poll_summary))

    except (KeyboardInterrupt, asyncio.CancelledError):
        interrupted = True
        log.warning("Interrupted — checkpoints saved, pending retries can resume next run")
        for model_short_name in pending:
            statuses[model_short_name] = "pending"
            _pending_progress[model_short_name] = last_counts.get(model_short_name, "?/?")

    await client.close()
    if not interrupted:
        log.info("[Retry] Done: {}", {m: s for m, s in statuses.items() if s != "skipped"})
    return statuses


async def _retry_failed_rows_v7(models_to_retry, v7_agent_template: str | None = None):
    """Re-submit failed rows for V7 models and merge into existing TSVs (Doubleword-shaped flow)."""
    import providers.v7.client as llm_v7

    all_rows = _load_input_rows()
    failed_manifest = llm_v7.load_failed_rows()
    client = llm_v7.create_client()
    statuses = {}

    pending = {}
    row_subsets = {}
    unavailable = llm_v7.load_unavailable_models()

    for model_short_name in models_to_retry:
        if model_short_name not in V7_MODELS:
            log.warning("[V7 Retry] '{}' not in V7_MODELS, skipping", model_short_name)
            statuses[model_short_name] = "skipped"
            continue
        if model_short_name in unavailable:
            _log_v7_skipped_marked_unavailable(
                model_short_name,
                unavailable[model_short_name],
                _v7_model_cfg_for_run(model_short_name, v7_agent_template),
            )
            statuses[model_short_name] = "skipped"
            continue
        failed_row_nums = failed_manifest.get(model_short_name)
        if not failed_row_nums:
            log.info("[V7 Retry] No failed rows for '{}', skipping", model_short_name)
            statuses[model_short_name] = "skipped"
            continue
        out_filename = f"data/playgroup_dev_extracted__v7__{model_short_name}.tsv"
        if not os.path.exists(out_filename):
            log.warning("[V7 Retry] No output for '{}' — run full extraction first", model_short_name)
            statuses[model_short_name] = "skipped"
            continue

        failed_set = set(failed_row_nums)
        subset = [(rn, pdf, text) for rn, pdf, text in all_rows if rn in failed_set]
        row_subsets[model_short_name] = subset
        model_cfg = _v7_model_cfg_for_run(model_short_name, v7_agent_template)
        log.info("[V7 Retry] Submitting {} failed row(s) for '{}' ({})",
                 len(subset), model_short_name, model_cfg["model"])
        try:
            batch_id = await llm_v7.submit_batch(
                client, model_short_name, model_cfg["model"],
                PROMPT_TEMPLATE, _v7_submit_rows(subset, model_cfg),
                extra_params=model_cfg.get("extra_params"),
                model_cfg=model_cfg,
            )
        except Exception as e:
            reason = str(e)
            log.error("[V7 Retry] Submit failed for '{}': {}", model_short_name, reason)
            llm_v7.mark_model_unavailable(model_short_name, reason)
            statuses[model_short_name] = "skipped"
            continue
        pending[model_short_name] = batch_id
        log.info("[V7 Retry] Submitted {}: batch {}", model_short_name, batch_id)

    if not pending:
        log.info("[V7 Retry] Nothing to retry")
        await client.aclose()
        return statuses

    log.info("[V7 Retry] Polling {} batch(es)...", len(pending))
    interrupted = False
    last_counts = {}
    try:
        while pending:
            await asyncio.sleep(V7_POLL_INTERVAL)
            done = []
            for model_short_name, batch_id in pending.items():
                try:
                    status, output_file_id, _err_fid, counts = await llm_v7.poll_batch(client, batch_id)
                except Exception as e:
                    log.error("[V7 Retry][{}] Poll error: {}", model_short_name, e)
                    continue
                last_counts[model_short_name] = f"{counts.get('completed', '?')}/{counts.get('total', '?')}"
                log.debug("[V7 Retry] {} {}/{}", model_short_name, counts.get("completed"), counts.get("total"))
                if status == "completed":
                    new_results = await llm_v7.download_results(client, output_file_id)
                    rows_fixed, still_failed = _merge_v7_results(
                        model_short_name, new_results, row_subsets[model_short_name]
                    )
                    llm_v7.remove_checkpoint_entry(model_short_name)
                    done.append(model_short_name)
                    if still_failed == 0:
                        statuses[model_short_name] = "fixed"
                    elif rows_fixed > 0:
                        statuses[model_short_name] = "partial"
                    else:
                        statuses[model_short_name] = "still_failed"
                elif status == "failed":
                    llm_v7.remove_checkpoint_entry(model_short_name)
                    done.append(model_short_name)
                    statuses[model_short_name] = "failed"
            for m in done:
                del pending[m]
    except (KeyboardInterrupt, asyncio.CancelledError):
        interrupted = True
        for model_short_name in pending:
            statuses[model_short_name] = "pending"
            _pending_progress[model_short_name] = last_counts.get(model_short_name, "?/?")


    await client.aclose()
    if not interrupted:
        log.info("[V7 Retry] Done: {}", {m: s for m, s in statuses.items() if s != "skipped"})
    return statuses


async def _run_all_doubleword(models_to_run, completion_window="1h"):
    """Submit all Doubleword models, then poll all batches until complete.

    Returns dict of {model_short_name: status} where status is
    'completed', 'failed', or 'skipped'.
    """
    import time
    import providers.doubleword.client as llm_doubleword

    rows = _load_input_rows()
    checkpoint = llm_doubleword.load_checkpoint()
    unavailable = llm_doubleword.load_unavailable_models()
    client = llm_doubleword.create_client()
    statuses = {}  # model_short_name -> status

    # ── Phase 1: Triage models into new vs resumable ───────────
    pending = {}  # model_short_name -> batch_id (ordered: resumed first, then new)
    submitted_at = {}  # model_short_name -> epoch timestamp
    to_submit = []  # models needing fresh submission
    to_resume = []  # (model_short_name, batch_id, submitted_at) from checkpoint

    for model_short_name in models_to_run:
        model_cfg = DOUBLEWORD_MODELS[model_short_name]
        multimodal = model_cfg["multimodal"]
        out_filename = f"data/playgroup_dev_extracted__doubleword__{model_short_name}.tsv"

        if model_short_name in unavailable:
            log.warning("[Doubleword] Skipping {} — marked unavailable: {}", model_short_name, unavailable[model_short_name])
            statuses[model_short_name] = "skipped"
            continue

        if os.path.exists(out_filename):
            log.warning("[Doubleword] Skipping {} {}: {} already exists", model_short_name, _mod_tag(multimodal), out_filename)
            statuses[model_short_name] = "skipped"
            continue

        if model_short_name in checkpoint:
            to_resume.append(model_short_name)
        else:
            to_submit.append(model_short_name)

    # ── Phase 2: Submit new models first (get them queued ASAP) ──
    for model_short_name in to_submit:
        model_cfg = DOUBLEWORD_MODELS[model_short_name]
        multimodal = model_cfg["multimodal"]
        log.info("[Doubleword] Submitting {} ({}) {}, {} rows, window={}",
                 model_short_name, model_cfg['model'], _mod_tag(multimodal), len(rows), completion_window)
        try:
            batch_id = await llm_doubleword.submit_batch(
                client, model_short_name, model_cfg["model"],
                PROMPT_TEMPLATE, _dw_submit_rows(rows, model_cfg), completion_window,
                extra_params=model_cfg.get("extra_params"),
                model_cfg=model_cfg,
            )
        except Exception as e:
            reason = str(e)
            log.error("[Doubleword] Failed to submit '{}': {} — skipping", model_short_name, reason)
            llm_doubleword.mark_model_unavailable(model_short_name, reason)
            statuses[model_short_name] = "skipped"
            continue
        log.info("[Doubleword] Submitted {}: batch {}", model_short_name, batch_id)
        pending[model_short_name] = batch_id
        submitted_at[model_short_name] = time.time()

    # ── Phase 3: Verify and resume checkpointed models ───────────
    #   These were submitted earlier, so they're closer to completion.
    #   Added to pending AFTER new submissions so poll order is: resumed (oldest) first.
    resumed_pending = {}
    for model_short_name in to_resume:
        cp_entry = checkpoint[model_short_name]
        batch_id = cp_entry["batch_id"]
        try:
            status, _, _err_fid, counts = await llm_doubleword.poll_batch(client, batch_id)
        except Exception as e:
            log.warning("[Doubleword] Batch {} for {} not found ({}), resubmitting",
                        batch_id, model_short_name, e)
            llm_doubleword.remove_checkpoint_entry(model_short_name)
            model_cfg = DOUBLEWORD_MODELS[model_short_name]
            multimodal = model_cfg["multimodal"]
            log.info("[Doubleword] Submitting {} ({}) {}, {} rows, window={}",
                     model_short_name, model_cfg['model'], _mod_tag(multimodal), len(rows), completion_window)
            try:
                batch_id = await llm_doubleword.submit_batch(
                    client, model_short_name, model_cfg["model"],
                    PROMPT_TEMPLATE, _dw_submit_rows(rows, model_cfg), completion_window,
                    extra_params=model_cfg.get("extra_params"),
                    model_cfg=model_cfg,
                )
            except Exception as sub_e:
                reason = str(sub_e)
                log.error("[Doubleword] Failed to resubmit '{}': {} — skipping", model_short_name, reason)
                llm_doubleword.mark_model_unavailable(model_short_name, reason)
                statuses[model_short_name] = "skipped"
                continue
            log.info("[Doubleword] Submitted {}: batch {}", model_short_name, batch_id)
            pending[model_short_name] = batch_id
            submitted_at[model_short_name] = time.time()
            continue

        if status in ("completed", "in_progress", "validating", "finalizing"):
            multimodal = DOUBLEWORD_MODELS[model_short_name]["multimodal"]
            log.info("[Doubleword] Resuming {} {}: batch {} ({}, {}/{})",
                     model_short_name, _mod_tag(multimodal), batch_id, status, counts['completed'], counts['total'])
            resumed_pending[model_short_name] = batch_id
            submitted_at[model_short_name] = cp_entry.get("submitted_at", time.time())
        else:
            log.warning("[Doubleword] Batch {} for {} is {}, resubmitting", batch_id, model_short_name, status)
            llm_doubleword.remove_checkpoint_entry(model_short_name)
            model_cfg = DOUBLEWORD_MODELS[model_short_name]
            multimodal = model_cfg["multimodal"]
            log.info("[Doubleword] Submitting {} ({}) {}, {} rows, window={}",
                     model_short_name, model_cfg['model'], _mod_tag(multimodal), len(rows), completion_window)
            try:
                batch_id = await llm_doubleword.submit_batch(
                    client, model_short_name, model_cfg["model"],
                    PROMPT_TEMPLATE, _dw_submit_rows(rows, model_cfg), completion_window,
                    extra_params=model_cfg.get("extra_params"),
                    model_cfg=model_cfg,
                )
            except Exception as sub_e:
                reason = str(sub_e)
                log.error("[Doubleword] Failed to resubmit '{}': {} — skipping", model_short_name, reason)
                llm_doubleword.mark_model_unavailable(model_short_name, reason)
                statuses[model_short_name] = "skipped"
                continue
            log.info("[Doubleword] Submitted {}: batch {}", model_short_name, batch_id)
            pending[model_short_name] = batch_id
            submitted_at[model_short_name] = time.time()

    # Merge: resumed first (oldest, most likely to complete soon), then newly submitted
    pending = {**resumed_pending, **pending}

    if not pending:
        log.info("[Doubleword] All models already complete, nothing to do")
        await client.close()
        return statuses

    # ── Phase 4: Poll all batches until every one completes ──────
    #   Order: resumed (oldest) first, then newly submitted.
    #   Ctrl-C triggers a clean shutdown: checkpoints are preserved so
    #   the next run can resume where we left off.
    total_models = len(pending)
    completed_models = 0
    failed_models = 0
    log.info("[Doubleword] Polling {} batch(es)... (Ctrl-C to stop gracefully)", total_models)

    interrupted = False
    last_counts = {}
    try:
        while pending:
            await asyncio.sleep(DOUBLEWORD_POLL_INTERVAL)
            done = []
            poll_summary = []

            for model_short_name, batch_id in pending.items():
                try:
                    status, output_file_id, error_file_id, counts = await llm_doubleword.poll_batch(client, batch_id)
                except Exception as e:
                    log.error("[{}] Poll error: {}", model_short_name, e)
                    poll_summary.append(f"{model_short_name}:error")
                    continue

                last_counts[model_short_name] = f"{counts['completed']}/{counts['total']}"
                poll_summary.append(f"{model_short_name}:{counts['completed']}/{counts['total']}")

                if status == "completed":
                    api_created = counts.get("created_at")
                    api_completed = counts.get("completed_at")
                    if api_created and api_completed:
                        elapsed = api_completed - api_created
                    else:
                        elapsed = time.time() - submitted_at[model_short_name]
                    results = await llm_doubleword.download_results(client, output_file_id)
                    # Download error file for rows rejected before processing (e.g. context_length_exceeded)
                    if error_file_id:
                        pre_errors = await llm_doubleword.download_error_file(client, error_file_id)
                        if pre_errors:
                            log.warning("[{}] {} row(s) failed before processing (DW error file):",
                                        model_short_name, len(pre_errors))
                            for rn, emsg in sorted(pre_errors.items()):
                                log.warning("  row {}: {}", rn, emsg[:200])
                            # Inject into results so they appear as errors in call log
                            for rn, emsg in pre_errors.items():
                                if rn not in results:
                                    results[rn] = {"error": emsg}
                            # Parse ctx limit from error messages and auto-correct config
                            import providers.doubleword.sync as _sync
                            for emsg in pre_errors.values():
                                detected_ctx = _sync.extract_ctx_from_error(emsg)
                                if detected_ctx:
                                    cfg_ctx = DOUBLEWORD_MODELS[model_short_name].get("ctx", 0)
                                    if detected_ctx != cfg_ctx:
                                        log.warning("[{}] DW reports actual ctx limit: {:,} tokens "
                                                    "(config has {:,}) — auto-correcting",
                                                    model_short_name, detected_ctx, cfg_ctx)
                                        _sync.update_model_ctx(model_short_name, detected_ctx)
                                    break  # one correction per model per batch
                    model_cfg = DOUBLEWORD_MODELS[model_short_name]
                    if model_cfg.get("two_step_ocr") and model_cfg.get("ocr_extract_model"):
                        # Step-1 done: OCR text extracted. Now run step-2: JSON extraction batch.
                        extract_key = model_cfg["ocr_extract_model"]
                        extract_model_cfg = DOUBLEWORD_MODELS[extract_key]
                        log.info("[{}] two_step_ocr: step-1 OCR done ({} rows). "
                                 "Submitting step-2 extraction via {}…",
                                 model_short_name, len(results), extract_key)
                        step2_name = f"{model_short_name}::step2"
                        try:
                            step2_batch_id = await llm_doubleword.submit_text_extraction_batch(
                                client, step2_name, extract_model_cfg["model"],
                                results, rows, PROMPT_TEMPLATE,
                                completion_window=completion_window,
                                extra_params=extract_model_cfg.get("extra_params"),
                            )
                            # Poll step-2 synchronously (blocking until done)
                            s2_status, s2_out_fid, s2_err_fid, s2_counts = await llm_doubleword.poll_until_complete(
                                client, step2_batch_id, model_short_name, poll_interval=DOUBLEWORD_POLL_INTERVAL,
                            )
                            if s2_status == "completed" and s2_out_fid:
                                step2_results = await llm_doubleword.download_results(client, s2_out_fid)
                                if s2_err_fid:
                                    s2_pre_errs = await llm_doubleword.download_error_file(client, s2_err_fid)
                                    for rn, emsg in s2_pre_errs.items():
                                        if rn not in step2_results:
                                            step2_results[rn] = {"error": emsg}
                                _write_doubleword_results(model_short_name, step2_results, rows, elapsed, batch_id=batch_id)
                            else:
                                log.error("[{}] step-2 batch {}: {} — writing step-1 OCR text as fallback",
                                          model_short_name, step2_batch_id, s2_status)
                                _write_doubleword_results(model_short_name, results, rows, elapsed, batch_id=batch_id)
                        except Exception as s2_e:
                            log.error("[{}] step-2 extraction failed: {} — writing step-1 OCR text as fallback",
                                      model_short_name, s2_e)
                            _write_doubleword_results(model_short_name, results, rows, elapsed, batch_id=batch_id)
                    else:
                        _write_doubleword_results(model_short_name, results, rows, elapsed, batch_id=batch_id)
                    llm_doubleword.remove_checkpoint_entry(model_short_name)
                    done.append(model_short_name)
                    completed_models += 1
                    statuses[model_short_name] = "completed"
                    log.info("[{}] Batch done → https://app.doubleword.ai/batches/{}", model_short_name, batch_id)
                elif status in ("failed", "expired", "cancelled"):
                    if status == "expired":
                        log.error("[{}] Batch expired — next run will resubmit; "
                                  "consider --completion-window 24h if this recurs", model_short_name)
                    elif status == "failed":
                        log.error("[{}] Batch failed (DW server-side error) — "
                                  "next run will resubmit automatically", model_short_name)
                    else:
                        log.error("[{}] Batch was cancelled — resubmit manually or re-run", model_short_name)
                    if error_file_id:
                        pre_errors = await llm_doubleword.download_error_file(client, error_file_id)
                        if pre_errors:
                            log.error("[{}] {} row(s) in DW error file:", model_short_name, len(pre_errors))
                            for rn, emsg in sorted(pre_errors.items()):
                                log.error("  row {}: {}", rn, str(emsg)[:200])
                    llm_doubleword.remove_checkpoint_entry(model_short_name)
                    done.append(model_short_name)
                    failed_models += 1
                    statuses[model_short_name] = status
                    log.error("[{}] Batch {} → https://app.doubleword.ai/batches/{}", model_short_name, status, batch_id)

            for m in done:
                del pending[m]

            # Big-picture progress (debug-level to reduce noise during polling)
            remaining = len(pending)
            log.debug("[Polling] {}/{} done, {} pending, {} failed  |  {}",
                      completed_models, total_models, remaining, failed_models, "  ".join(poll_summary))

    except (KeyboardInterrupt, asyncio.CancelledError):
        interrupted = True
        log.warning("")
        log.warning("=" * 60)
        log.warning("Interrupted — shutting down gracefully")
        log.warning("  Completed so far: {}/{}", completed_models, total_models)
        log.warning("  Still pending   : {} (checkpoints saved, will resume next run)",
                     ", ".join(pending.keys()))
        log.warning("=" * 60)
        for model_short_name in pending:
            statuses[model_short_name] = "pending"
            _pending_progress[model_short_name] = last_counts.get(model_short_name, "?/?")

    await client.close()
    if not interrupted:
        log.info("[Doubleword] All batches complete ({} succeeded, {} failed)", completed_models, failed_models)
    return statuses


async def _run_all_v7(models_to_run, v7_agent_template: str | None = None):
    """Submit V7 entity jobs for each model, poll until outputs settle (checkpoint/resume like Doubleword)."""
    import time
    import providers.v7.client as llm_v7

    rows = _load_input_rows()
    checkpoint = llm_v7.load_checkpoint()
    unavailable = llm_v7.load_unavailable_models()
    client = llm_v7.create_client()
    statuses = {}

    pending = {}
    submitted_at = {}
    to_submit = []
    to_resume = []

    for model_short_name in models_to_run:
        model_cfg = _v7_model_cfg_for_run(model_short_name, v7_agent_template)
        multimodal = model_cfg["multimodal"]
        out_filename = f"data/playgroup_dev_extracted__v7__{model_short_name}.tsv"

        if model_short_name in unavailable:
            _log_v7_skipped_marked_unavailable(
                model_short_name,
                unavailable[model_short_name],
                model_cfg,
            )
            statuses[model_short_name] = "skipped"
            continue

        if os.path.exists(out_filename):
            log.warning("[V7] Skipping {} {}: {} already exists", model_short_name, _mod_tag(multimodal), out_filename)
            statuses[model_short_name] = "skipped"
            continue

        if model_short_name in checkpoint:
            to_resume.append(model_short_name)
        else:
            to_submit.append(model_short_name)

    for model_short_name in to_submit:
        model_cfg = _v7_model_cfg_for_run(model_short_name, v7_agent_template)
        multimodal = model_cfg["multimodal"]
        log.info("[V7] Submitting {} ({}) {}, {} rows",
                 model_short_name, model_cfg["model"], _mod_tag(multimodal), len(rows))
        try:
            batch_id = await llm_v7.submit_batch(
                client, model_short_name, model_cfg["model"],
                PROMPT_TEMPLATE, _v7_submit_rows(rows, model_cfg),
                extra_params=model_cfg.get("extra_params"),
                model_cfg=model_cfg,
            )
        except Exception as e:
            reason = str(e)
            log.error("[V7] Failed to submit '{}': {} — skipping", model_short_name, reason)
            llm_v7.mark_model_unavailable(model_short_name, reason)
            statuses[model_short_name] = "skipped"
            continue
        log.info("[V7] Submitted {}: batch {}", model_short_name, batch_id)
        pending[model_short_name] = batch_id
        submitted_at[model_short_name] = time.time()

    resumed_pending = {}
    for model_short_name in to_resume:
        model_cfg = _v7_model_cfg_for_run(model_short_name, v7_agent_template)
        multimodal = model_cfg["multimodal"]
        cp_entry = checkpoint[model_short_name]
        batch_id = cp_entry["batch_id"]
        try:
            status, _, _err_fid, counts = await llm_v7.poll_batch(client, batch_id)
        except Exception as e:
            log.warning("[V7] Batch {} for {} poll failed ({}), resubmitting", batch_id, model_short_name, e)
            llm_v7.remove_checkpoint_entry(model_short_name)
            log.info("[V7] Submitting {} ({}) {}, {} rows",
                     model_short_name, model_cfg["model"], _mod_tag(multimodal), len(rows))
            try:
                batch_id = await llm_v7.submit_batch(
                    client, model_short_name, model_cfg["model"],
                    PROMPT_TEMPLATE, _v7_submit_rows(rows, model_cfg),
                    extra_params=model_cfg.get("extra_params"),
                    model_cfg=model_cfg,
                )
            except Exception as sub_e:
                reason = str(sub_e)
                log.error("[V7] Failed to resubmit '{}': {} — skipping", model_short_name, reason)
                llm_v7.mark_model_unavailable(model_short_name, reason)
                statuses[model_short_name] = "skipped"
                continue
            pending[model_short_name] = batch_id
            submitted_at[model_short_name] = time.time()
            continue

        if status in ("completed", "in_progress"):
            log.info("[V7] Resuming {} {}: batch {} ({}, {}/{})",
                     model_short_name, _mod_tag(multimodal), batch_id, status, counts["completed"], counts["total"])
            resumed_pending[model_short_name] = batch_id
            submitted_at[model_short_name] = cp_entry.get("submitted_at", time.time())
        else:
            log.warning("[V7] Batch {} for {} is {}, resubmitting", batch_id, model_short_name, status)
            llm_v7.remove_checkpoint_entry(model_short_name)
            model_cfg = _v7_model_cfg_for_run(model_short_name, v7_agent_template)
            multimodal = model_cfg["multimodal"]
            log.info("[V7] Submitting {} ({}) {}, {} rows",
                     model_short_name, model_cfg["model"], _mod_tag(multimodal), len(rows))
            try:
                batch_id = await llm_v7.submit_batch(
                    client, model_short_name, model_cfg["model"],
                    PROMPT_TEMPLATE, _v7_submit_rows(rows, model_cfg),
                    extra_params=model_cfg.get("extra_params"),
                    model_cfg=model_cfg,
                )
            except Exception as sub_e:
                reason = str(sub_e)
                log.error("[V7] Failed to resubmit '{}': {} — skipping", model_short_name, reason)
                llm_v7.mark_model_unavailable(model_short_name, reason)
                statuses[model_short_name] = "skipped"
                continue
            pending[model_short_name] = batch_id
            submitted_at[model_short_name] = time.time()

    pending = {**resumed_pending, **pending}

    if not pending:
        log.info("[V7] All models already complete, nothing to do")
        await client.aclose()
        return statuses

    total_models = len(pending)
    completed_models = 0
    failed_models = 0
    log.info("[V7] Polling {} job(s)... (Ctrl-C stops gracefully)", total_models)

    interrupted = False
    last_counts = {}
    try:
        while pending:
            await asyncio.sleep(V7_POLL_INTERVAL)
            done = []
            poll_summary = []

            for model_short_name, batch_id in pending.items():
                try:
                    status, output_file_id, _err_fid, counts = await llm_v7.poll_batch(client, batch_id)
                except Exception as e:
                    log.error("[{}] Poll error: {}", model_short_name, e)
                    poll_summary.append(f"{model_short_name}:error")
                    continue

                last_counts[model_short_name] = f"{counts['completed']}/{counts['total']}"
                poll_summary.append(f"{model_short_name}:{counts['completed']}/{counts['total']}")

                if status == "completed":
                    api_created = counts.get("created_at")
                    api_completed = counts.get("completed_at")
                    if api_created and api_completed:
                        elapsed = float(api_completed) - float(api_created)
                    else:
                        elapsed = time.time() - submitted_at[model_short_name]
                    results = await llm_v7.download_results(client, output_file_id)
                    _write_v7_results(model_short_name, results, rows, elapsed, batch_id=batch_id)
                    llm_v7.remove_checkpoint_entry(model_short_name)
                    done.append(model_short_name)
                    completed_models += 1
                    statuses[model_short_name] = "completed"
                elif status == "failed":
                    llm_v7.remove_checkpoint_entry(model_short_name)
                    done.append(model_short_name)
                    failed_models += 1
                    statuses[model_short_name] = "failed"

            for m in done:
                del pending[m]

            remaining = len(pending)
            log.debug("[V7 Polling] {} pending  |  {}", remaining, "  ".join(poll_summary))

    except (KeyboardInterrupt, asyncio.CancelledError):
        interrupted = True
        log.warning("Interrupted — V7 checkpoints saved; re-run to resume")
        for model_short_name in pending:
            statuses[model_short_name] = "pending"
            _pending_progress[model_short_name] = last_counts.get(model_short_name, "?/?")


    await client.aclose()
    if not interrupted:
        log.info("[V7] All jobs settled ({} succeeded, {} failed)", completed_models, failed_models)
    return statuses


# ═══════════════════════════════════════════════════════════════════
#  Run summary
# ═══════════════════════════════════════════════════════════════════

_PROVIDER_TO_TSV_PREFIX: dict[str, str] = {
    "openrouter": "openrouter",
    "doubleword": "doubleword",
    "google": "google",
    "cerebras": "cerebras",
    "v7": "v7",
    "nebius": "nebius",
    "fireworks": "fireworks",
}


def _check_stats(
    stats_file: str = STATS_FILENAME, data_dir: str = "data"
) -> list[dict]:
    """Check each stats row has a matching TSV and rows_with_values matches actual count.

    Returns a list of mismatch dicts (empty = clean). Never deletes or modifies files.
    Each dict has 'issue' (missing_tsv | count_mismatch), 'provider', 'model', 'tsv_path',
    and for count_mismatch: 'stats_rows_with_values' and 'tsv_actual_filled'.
    """
    mismatches: list[dict] = []
    if not os.path.exists(stats_file):
        return mismatches

    with open(stats_file, newline="") as f:
        for row in csv.DictReader(f):
            provider = row.get("provider", "").strip()
            model = row.get("model_short_name", "").strip()
            prefix = _PROVIDER_TO_TSV_PREFIX.get(provider.lower(), provider.lower())
            safe_model = model.replace("/", "__")
            tsv_path = f"{data_dir}/playgroup_dev_extracted__{prefix}__{safe_model}.tsv"

            if not os.path.exists(tsv_path):
                mismatches.append({
                    "issue": "missing_tsv",
                    "provider": provider,
                    "model": model,
                    "tsv_path": tsv_path,
                })
                continue

            with open(tsv_path) as tsv_f:
                lines = tsv_f.read().splitlines()

            # A line has values when it contains at least one key=value pair
            # that does not start with "error=" — same logic as _cerebras_tsv_counts.
            actual_filled = sum(
                1 for line in lines
                if any(
                    "=" in pair and not pair.startswith("error=")
                    for pair in line.split("\t")
                )
            )
            expected_filled = int(row.get("rows_with_values", 0))
            if actual_filled != expected_filled:
                mismatches.append({
                    "issue": "count_mismatch",
                    "provider": provider,
                    "model": model,
                    "tsv_path": tsv_path,
                    "stats_rows_with_values": expected_filled,
                    "tsv_actual_filled": actual_filled,
                })

    return mismatches


def _print_provider_plan(provider, models, checkpoint=None):
    """Print pre-run plan for a provider group showing what will run/skip/resume."""
    to_run = []
    to_skip = []
    to_resume = []
    for m in models:
        out_filename = f"data/playgroup_dev_extracted__{provider}__{m}.tsv"
        if os.path.exists(out_filename):
            to_skip.append(m)
        elif checkpoint and m in checkpoint:
            to_resume.append(m)
        else:
            to_run.append(m)

    log.info("[{}] {} models", provider.capitalize(), len(models))
    if to_run:
        log.info("  Will run  : {}", ", ".join(to_run))
    if to_resume:
        log.info("  Resuming  : {}", ", ".join(to_resume))
    if to_skip:
        log.warning("  Skipping  : {} (output exists)", ", ".join(to_skip))
    if not to_run and not to_resume:
        log.warning("  Nothing to do (all skipped)")


def _print_run_summary(all_statuses):
    """Print a final summary table grouped by provider and status."""
    if not all_statuses:
        return

    # Group by status
    by_status = {}
    for (provider, model), status in all_statuses.items():
        by_status.setdefault(status, []).append((provider, model))

    log.info("=" * 60)
    log.info("Run Summary")
    log.info("=" * 60)
    for status in ("completed", "skipped", "pending", "interrupted", "failed", "cancelled", "expired", "unknown"):
        models = by_status.get(status, [])
        if not models:
            continue
        label = status.capitalize().ljust(10)
        if status == "pending":
            model_list = ", ".join(
                f"{m} ({p}, {_pending_progress.get(m, '?/?')})" for p, m in models
            )
        else:
            model_list = ", ".join(f"{m} ({p})" for p, m in models)
        level = "ERROR" if status in ("failed", "cancelled", "expired", "unknown") else "INFO"
        if status == "pending":
            log.log(level, "  {}: {} — will resume next run", label, model_list)
        else:
            log.log(level, "  {}: {}", label, model_list)

    total = len(all_statuses)
    completed = len(by_status.get("completed", []))
    skipped = len(by_status.get("skipped", []))
    pending_count = len(by_status.get("pending", []))
    failed_count = sum(len(by_status.get(s, [])) for s in ("failed", "cancelled", "expired", "unknown"))
    parts = [f"Total: {total}", f"Completed: {completed}", f"Skipped: {skipped}"]
    if pending_count:
        parts.append(f"Pending: {pending_count}")
    parts.append(f"Failed: {failed_count}")
    log.info("  {}",  "  |  ".join(parts))
    log.info("=" * 60)


# ═══════════════════════════════════════════════════════════════════
#  CLI — auto-detects backend from model prefix
# ═══════════════════════════════════════════════════════════════════

def _warn_potentially_deprecated(model_short_name, model_cfg):
    if not model_cfg.get("potentially_deprecated"):
        return
    log.warning(
        "[Extractor] '{}' ({}) is potentially_deprecated; first noticed missing: {}; reason: {}. "
        "The model remains runnable.",
        model_short_name, model_cfg["model"], model_cfg.get("first_noticed_missing", "unknown"),
        model_cfg.get("deprecation_reason", "not specified"),
    )


def _announce_potentially_deprecated(provider, flagged_models):
    if not flagged_models:
        return
    log.warning("=" * 60)
    log.warning("⚠  {} POTENTIALLY DEPRECATED {} model(s) — still running:", len(flagged_models), provider)
    for short_name, cfg in flagged_models.items():
        log.warning("    • {} ({}) — first noticed missing: {}; reason: {}",
                    short_name, cfg["model"], cfg.get("first_noticed_missing", "unknown"),
                    cfg.get("deprecation_reason", "not specified"))
    log.warning("  These models are included in runs — flag is informational only.")
    log.warning("  Confirm and set 'deprecated': True manually to fully retire.")
    log.warning("=" * 60)


def _resolve_model(model_short_name):
    """Return backend string ('google', 'doubleword', 'v7', or 'openrouter') or exit with error.

    potentially_deprecated models are NOT skipped — they still run normally.
    Models with 'deprecated': True are blocked and cause a hard exit.
    """
    if model_short_name in GOOGLE_MODELS:
        return "google"
    if model_short_name in CEREBRAS_MODELS:
        return "cerebras"
    if model_short_name in NEBIUS_MODELS:
        return "nebius"
    if model_short_name in FIREWORKS_MODELS:
        return "fireworks"
    _v7_prefixes = {k.split("/")[0] for k in V7_MODELS if "/" in k}
    if model_short_name in V7_MODELS or model_short_name.split("/")[0] in _v7_prefixes:
        return "v7"
    if model_short_name in DOUBLEWORD_MODELS:
        cfg = DOUBLEWORD_MODELS[model_short_name]
        if cfg.get("deprecated"):
            log.error("[Extractor] '{}' is deprecated and cannot be run. Remove it from your model list.", model_short_name)
            sys.exit(1)
        _warn_potentially_deprecated(model_short_name, cfg)
        return "doubleword"
    if model_short_name in OPENROUTER_MODELS:
        _warn_potentially_deprecated(model_short_name, OPENROUTER_MODELS[model_short_name])
        return "openrouter"
    available_or = ", ".join(f"{k}{_mod_tag(OPENROUTER_MODELS[k]['multimodal'])}" for k in OPENROUTER_MODELS)
    available_dw = ", ".join(f"{k}{_mod_tag(DOUBLEWORD_MODELS[k]['multimodal'])}" for k in DOUBLEWORD_MODELS)
    available_v7 = ", ".join(f"{k}{_mod_tag(V7_MODELS[k]['multimodal'])}" for k in V7_MODELS)
    available_goog = ", ".join(f"{k}{_mod_tag(GOOGLE_MODELS[k]['multimodal'])}" for k in GOOGLE_MODELS)
    available_cb = ", ".join(f"{k}{_mod_tag(CEREBRAS_MODELS[k]['multimodal'])}" for k in CEREBRAS_MODELS)
    available_nb = ", ".join(f"{k}{_mod_tag(NEBIUS_MODELS[k]['multimodal'])}" for k in NEBIUS_MODELS)
    available_fw = ", ".join(f"{k}{_mod_tag(FIREWORKS_MODELS[k]['multimodal'])}" for k in FIREWORKS_MODELS)
    log.error("Unknown model '{}'.", model_short_name)
    log.error("  OpenRouter models: {}", available_or)
    log.error("  Doubleword models: {}", available_dw)
    log.error("  V7 Go models: {}", available_v7)
    log.error("  Google models: {}", available_goog)
    log.error("  Cerebras models: {}", available_cb)
    log.error("  Nebius models: {}", available_nb)
    log.error("  Fireworks models: {}", available_fw)
    sys.exit(1)


async def main():
    global DOUBLEWORD_MODELS, ALL_MODELS
    # Detect DW model changes at startup (skipped for explicit non-DW runs)
    import sys as _sys
    _argv = _sys.argv[1:]
    _explicitly_non_dw = (
        ("--all-openrouter" in _argv or "--all-v7" in _argv or "--all-google" in _argv
         or "--all-cerebras" in _argv or "--all-nebius" in _argv or "--all-fireworks" in _argv)
        and "--all-doubleword" not in _argv
        and not any(a.startswith("dw-") for a in _argv)
    )
    import providers.doubleword.sync as sync_doubleword_models
    if not _explicitly_non_dw:
        changed = sync_doubleword_models.sync_from_api(write=True)
        if changed:
            import importlib
            import providers.doubleword.models as _cfg_dw
            importlib.reload(_cfg_dw)
            DOUBLEWORD_MODELS = _cfg_dw.DOUBLEWORD_MODELS
            ALL_MODELS = {**OPENROUTER_MODELS, **DOUBLEWORD_MODELS, **V7_MODELS, **GOOGLE_MODELS, **CEREBRAS_MODELS, **NEBIUS_MODELS, **FIREWORKS_MODELS}

    # Full pricing sync from docs (disabled by default — docs IDs historically mismatched)
    if not os.getenv("SKIP_DOUBLEWORD_SYNC"):
        sync_doubleword_models.sync()
        import importlib
        import providers.doubleword.models as _cfg_dw
        importlib.reload(_cfg_dw)
        DOUBLEWORD_MODELS = _cfg_dw.DOUBLEWORD_MODELS
        ALL_MODELS = {**OPENROUTER_MODELS, **DOUBLEWORD_MODELS, **V7_MODELS, **GOOGLE_MODELS, **CEREBRAS_MODELS, **NEBIUS_MODELS, **FIREWORKS_MODELS}

    parser = argparse.ArgumentParser(
        description="Extract charity data via OpenRouter, Doubleword Batch API, or V7 Go agents. "
                    "Backend is auto-detected from model registry keys (see config_models_*.py)."
    )
    parser.add_argument("models", nargs="*",
                        help="Model short names to run (default: all models from both providers)")
    parser.add_argument("--completion-window", default="1h", choices=["1h", "24h"],
                        help="Doubleword batch completion window (default: 1h)")
    parser.add_argument("--retry-failed", action="store_true",
                        help="Re-run only failed rows and merge results (DW/V7 resubmit; OpenRouter/Google/Cerebras/Nebius/Fireworks re-call error/blank rows)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--all-doubleword", action="store_true",
                       help="Run only Doubleword models")
    group.add_argument("--all-openrouter", action="store_true",
                       help="Run only OpenRouter models")
    group.add_argument("--all-v7", action="store_true",
                       help="Run only V7 Go models; refresh agent_template_json from the API before submit, "
                            "then use preflight + auto-ensure for missing properties per Go Agent v2 run")
    group.add_argument("--all-google", action="store_true",
                       help="Run only Google DeepMind Gemini models (direct API, synchronous per-row)")
    group.add_argument("--all-cerebras", action="store_true",
                       help="Run only Cerebras models (direct API, synchronous per-row)")
    group.add_argument("--all-nebius", action="store_true",
                       help="Run only Nebius Token Factory models (direct API, synchronous per-row)")
    group.add_argument("--all-fireworks", action="store_true",
                       help="Run only Fireworks AI models (direct API, synchronous per-row)")
    parser.add_argument(
        "--v7-agent-template",
        metavar="PATH",
        default=None,
        help="Go Agent v2 project export JSON: sets agent_template_json for every V7 model in this run "
             "(overrides config_models_v7); relative paths resolve from repo root like the default filename",
    )
    parser.add_argument(
        "--check-stats",
        action="store_true",
        help="Check that every row in extraction_stats.csv has a matching TSV and that "
             "rows_with_values matches the actual count in the file. Reports mismatches; "
             "never deletes or modifies files. Exits 1 if any mismatch is found.",
    )
    args = parser.parse_args()

    if args.check_stats:
        mismatches = _check_stats()
        if not mismatches:
            log.info("[check-stats] PASS — all {} rows in {} have matching TSVs with correct counts",
                     sum(1 for _ in open(STATS_FILENAME, newline="") if _.strip()) - 1
                     if os.path.exists(STATS_FILENAME) else 0,
                     STATS_FILENAME)
        else:
            for m in mismatches:
                if m["issue"] == "missing_tsv":
                    log.error("[check-stats] MISSING TSV  provider={} model={}  expected={}",
                              m["provider"], m["model"], m["tsv_path"])
                else:
                    log.error("[check-stats] COUNT MISMATCH  provider={} model={}  stats={} tsv={}  path={}",
                              m["provider"], m["model"],
                              m["stats_rows_with_values"], m["tsv_actual_filled"], m["tsv_path"])
            log.error("[check-stats] FAIL — {} mismatch(es) found", len(mismatches))
            sys.exit(1)
        return

    if args.v7_agent_template:
        _v7_t = _resolve_v7_agent_template_cli_path(args.v7_agent_template)
        if not os.path.isfile(_v7_t) and not args.all_v7:
            parser.error(
                f"--v7-agent-template: not a file: {_v7_t} (omit the flag or use --all-v7 to sync from the API first)"
            )
        args.v7_agent_template = _v7_t

    # Announce potentially_deprecated models (informational — they still run)
    pdep_dw = {k: v for k, v in DOUBLEWORD_MODELS.items() if v.get("potentially_deprecated")}
    pdep_or = {k: v for k, v in OPENROUTER_MODELS.items() if v.get("potentially_deprecated")}
    _announce_potentially_deprecated("Doubleword", pdep_dw)
    _announce_potentially_deprecated("OpenRouter", pdep_or)

    if args.models:
        models_to_run = args.models
    elif args.all_doubleword:
        models_to_run = list(DOUBLEWORD_MODELS)   # includes potentially_deprecated
    elif args.all_openrouter:
        models_to_run = list(OPENROUTER_MODELS)
    elif args.all_v7:
        models_to_run = list(V7_MODELS)
    elif args.all_google:
        models_to_run = [
            k for k, v in GOOGLE_MODELS.items()
            if not v.get("notes", "").startswith("UNSUPPORTED:")
        ]
    elif args.all_cerebras:
        models_to_run = list(CEREBRAS_MODELS)
    elif args.all_nebius:
        models_to_run = list(NEBIUS_MODELS)
    elif args.all_fireworks:
        models_to_run = [
            k for k, v in FIREWORKS_MODELS.items()
            if not v.get("notes", "").startswith("UNSUPPORTED:")
        ]
    else:
        models_to_run = list(ALL_MODELS)           # includes potentially_deprecated

    # Partition models by backend
    dw_models = []
    v7_models = []
    or_models = []
    google_models = []
    cerebras_models = []
    nebius_models = []
    fireworks_models = []
    for model_short_name in models_to_run:
        backend = _resolve_model(model_short_name)
        if backend == "doubleword":
            dw_models.append(model_short_name)
        elif backend == "v7":
            v7_models.append(model_short_name)
        elif backend == "google":
            google_models.append(model_short_name)
        elif backend == "cerebras":
            cerebras_models.append(model_short_name)
        elif backend == "nebius":
            nebius_models.append(model_short_name)
        elif backend == "fireworks":
            fireworks_models.append(model_short_name)
        else:
            or_models.append(model_short_name)

    # Print run plan
    log.info("=" * 60)
    log.info("Extraction run: {} OpenRouter + {} Doubleword + {} V7 + {} Google + {} Cerebras + {} Nebius + {} Fireworks models",
             len(or_models), len(dw_models), len(v7_models), len(google_models), len(cerebras_models), len(nebius_models), len(fireworks_models))
    log.info("=" * 60)

    if or_models:
        _print_provider_plan("openrouter", or_models)
    if dw_models:
        from llm_doubleword import load_checkpoint
        _print_provider_plan("doubleword", dw_models, checkpoint=load_checkpoint())
    if v7_models:
        from llm_v7 import load_checkpoint as _v7_load_checkpoint
        _print_provider_plan("v7", v7_models, checkpoint=_v7_load_checkpoint())
        if args.v7_agent_template:
            log.info("[V7] Using --v7-agent-template: {}", args.v7_agent_template)
    elif args.v7_agent_template:
        log.warning("--v7-agent-template ignored: no V7 models in this run")
    if google_models:
        _print_provider_plan("google", google_models)
    if cerebras_models:
        _print_provider_plan("cerebras", cerebras_models)
    if nebius_models:
        _print_provider_plan("nebius", nebius_models)
    if fireworks_models:
        _print_provider_plan("fireworks", fireworks_models)

    all_statuses = {}  # (provider, model) -> status

    # Run OpenRouter models sequentially (sync, one row at a time)
    if or_models:
        log.info("-" * 60)
        log.info("Starting OpenRouter ({} models)", len(or_models))
        log.info("-" * 60)
        for model_short_name in or_models:
            status = _run_openrouter(model_short_name, retry_failed=args.retry_failed)
            all_statuses[("openrouter", model_short_name)] = status or "failed"

    # Run Google models sequentially (sync, one row at a time — mirrors OpenRouter)
    if google_models:
        log.info("-" * 60)
        log.info("Starting Google ({} models)", len(google_models))
        log.info("-" * 60)
        for model_short_name in google_models:
            status = _run_google(model_short_name, retry_failed=args.retry_failed)
            all_statuses[("google", model_short_name)] = status or "failed"

    # Run Cerebras models sequentially (sync, one row at a time — mirrors Google)
    if cerebras_models:
        log.info("-" * 60)
        log.info("Starting Cerebras ({} models)", len(cerebras_models))
        log.info("-" * 60)
        for model_short_name in cerebras_models:
            status = _run_cerebras(model_short_name, retry_failed=args.retry_failed)
            all_statuses[("cerebras", model_short_name)] = status or "failed"

    # Run Nebius models sequentially (sync, one row at a time)
    if nebius_models:
        log.info("-" * 60)
        log.info("Starting Nebius ({} models)", len(nebius_models))
        log.info("-" * 60)
        for model_short_name in nebius_models:
            status = _run_nebius(model_short_name, retry_failed=args.retry_failed)
            all_statuses[("nebius", model_short_name)] = status or "failed"

    # Run Fireworks models sequentially (sync, one row at a time)
    if fireworks_models:
        log.info("-" * 60)
        log.info("Starting Fireworks ({} models)", len(fireworks_models))
        log.info("-" * 60)
        for model_short_name in fireworks_models:
            status = _run_fireworks(model_short_name, retry_failed=args.retry_failed)
            all_statuses[("fireworks", model_short_name)] = status or "failed"

    # Run Doubleword models — either full run or retry-failed-rows only
    if dw_models:
        log.info("-" * 60)
        if args.retry_failed:
            log.info("Doubleword retry-failed ({} model(s) to check)", len(dw_models))
            log.info("-" * 60)
            dw_statuses = await _retry_failed_rows_doubleword(dw_models, args.completion_window) or {}
        else:
            log.info("Starting Doubleword ({} models)", len(dw_models))
            log.info("-" * 60)
            dw_statuses = await _run_all_doubleword(dw_models, args.completion_window) or {}
        for model_short_name in dw_models:
            all_statuses[("doubleword", model_short_name)] = dw_statuses.get(model_short_name, "unknown")

    if v7_models:
        log.info("-" * 60)
        if args.all_v7:
            try:
                _v7_sync_templates_when_all_v7(v7_models, args.v7_agent_template)
            except Exception as e:
                log.error("[V7] --all-v7 template sync failed: {}", e)
                for model_short_name in v7_models:
                    all_statuses[("v7", model_short_name)] = "failed"
            else:
                if args.retry_failed:
                    log.info("V7 retry-failed ({} model(s) to check)", len(v7_models))
                    log.info("-" * 60)
                    v7_statuses = await _retry_failed_rows_v7(v7_models, args.v7_agent_template) or {}
                else:
                    log.info("Starting V7 ({} models)", len(v7_models))
                    log.info("-" * 60)
                    v7_statuses = await _run_all_v7(v7_models, args.v7_agent_template) or {}
                for model_short_name in v7_models:
                    all_statuses[("v7", model_short_name)] = v7_statuses.get(model_short_name, "unknown")
        else:
            if args.retry_failed:
                log.info("V7 retry-failed ({} model(s) to check)", len(v7_models))
                log.info("-" * 60)
                v7_statuses = await _retry_failed_rows_v7(v7_models, args.v7_agent_template) or {}
            else:
                log.info("Starting V7 ({} models)", len(v7_models))
                log.info("-" * 60)
                v7_statuses = await _run_all_v7(v7_models, args.v7_agent_template) or {}
            for model_short_name in v7_models:
                all_statuses[("v7", model_short_name)] = v7_statuses.get(model_short_name, "unknown")

    # Final summary
    _print_run_summary(all_statuses)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.warning("\nShutdown complete.")
