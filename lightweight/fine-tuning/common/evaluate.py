"""Scoring of answer-writer outputs.

Three groups of metrics, all computed from the raw model output and the gold labels:

1. Format and grounding (the metrics of the original Kaggle notebooks):
   `valid_json`, `correct_abstention`, `valid_chunk_ids`, `citation_aligned`
   (the quote in `fonte` appears in a cited chunk: grounding, not correctness).
2. Content accuracy (automatic proxies, answerable questions only):
   - `gold_value_match`: the gold value (the key fact, e.g. "30 giorni dalla verbalizzazione")
     appears in `risposta` after normalization (case, spaces, apostrophes). Strict.
   - `gold_numbers_match`: every number of the gold value appears in `risposta`
     ("50.000" = "50000"; None when the gold value has no number).
   - `content_match`: `gold_value_match` or `gold_numbers_match`.
   - `token_f1`: word-overlap F1 between `risposta` and the gold answer (SQuAD-style),
     partial credit for paraphrases.
   - `cites_gold_chunk`: at least one cited chunk is a gold chunk.
   - `false_abstention`: "Non indicato nei documenti." on a question that has an answer.
3. Latency, per generated answer: seconds, generated tokens, tokens per second.

`correct` (the headline `accuracy`) counts a question as right when
- answerable: `content_match` and `citation_aligned` (right fact, backed by a real quote);
- not answerable: `correct_abstention`.
A question that was not generated (too long for the context) counts as wrong.
These are automatic estimates. Human review on a golden set is the real check.

`check_citations` needs no gold label: usable at runtime (pipeline, verification).
"""
from __future__ import annotations

import json
import re
import statistics

from prompt import ABSENT_ANSWER

_NUMBER = re.compile(r"\d[\d.,]*\d|\d")
_WORD = re.compile(r"\w+")
CONTENT_KEYS = ("gold_value_match", "gold_numbers_match", "content_match",
                "token_f1", "cites_gold_chunk", "false_abstention")


def normalize(value) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.replace("’", "'").split()).casefold()


def numbers(text) -> set[str]:
    """Numbers in a text, written one way: '50.000' and '50000' -> '50000', '2,5' -> '2.5'."""
    found = set()
    for token in _NUMBER.findall(text if isinstance(text, str) else ""):
        if "," in token:                                    # Italian decimal comma
            token = token.replace(".", "").replace(",", ".")
        elif re.fullmatch(r"\d{1,3}(\.\d{3})+", token):      # thousands separator
            token = token.replace(".", "")
        found.add(token.rstrip("."))
    return found


def token_f1(prediction, reference) -> float:
    pred = _WORD.findall(normalize(prediction))
    ref = _WORD.findall(normalize(reference))
    if not pred or not ref:
        return float(pred == ref)
    common = sum(min(pred.count(w), ref.count(w)) for w in set(pred) & set(ref))
    if common == 0:
        return 0.0
    precision, recall = common / len(pred), common / len(ref)
    return 2 * precision * recall / (precision + recall)


def parse_answer(raw: str) -> dict | None:
    """The model must return one JSON object. None when it did not."""
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def check_citations(answer: dict, evidence_record: list[dict]) -> dict:
    source = answer.get("fonte")
    chunk_ids = answer.get("chunk_ids")
    evidence = {str(c["chunk_id"]): normalize(c["text"]) for c in evidence_record}
    valid_chunk_ids = (
        isinstance(chunk_ids, list)
        and len(chunk_ids) > 0
        and all(isinstance(cid, str) and cid in evidence for cid in chunk_ids)
    )
    if isinstance(source, str):
        quotes = [source]
    elif isinstance(source, list):
        quotes = source
    else:
        quotes = []
    citation_aligned = (
        valid_chunk_ids
        and len(quotes) > 0
        and all(
            isinstance(q, str)
            and bool(normalize(q))
            and any(normalize(q) in evidence[cid] for cid in chunk_ids)
            for q in quotes
        )
    )
    return {"valid_chunk_ids": valid_chunk_ids, "citation_aligned": bool(citation_aligned)}


def _content(parsed: dict | None, item: dict) -> dict:
    """Content-accuracy proxies for one question. None where the metric does not apply."""
    if item["expected_behavior"] != "answer":
        return {k: None for k in CONTENT_KEYS}
    support = item.get("support", {})
    parsed = parsed or {}
    answer = parsed.get("risposta") if isinstance(parsed.get("risposta"), str) else ""
    gold_value = support.get("gold_value") or ""
    gold_numbers = numbers(gold_value)
    value_match = bool(gold_value) and normalize(gold_value) in normalize(answer)
    numbers_match = (gold_numbers <= numbers(answer)) if gold_numbers else None
    cited = parsed.get("chunk_ids") if isinstance(parsed.get("chunk_ids"), list) else []
    gold_chunks = set(map(str, support.get("gold_chunk_ids") or []))
    return {
        "gold_value_match": value_match,
        "gold_numbers_match": numbers_match,
        "content_match": value_match or bool(numbers_match),
        "token_f1": round(token_f1(answer, item["target"]["risposta"]), 4),
        "cites_gold_chunk": bool(gold_chunks & set(map(str, cited))),
        "false_abstention": normalize(answer) == normalize(ABSENT_ANSWER),
    }


def assess(raw_answer: str, item: dict) -> dict:
    """All metrics for one question (an eval-input record from `build_data.build_eval_record`)."""
    parsed = parse_answer(raw_answer)
    if parsed is None:
        result = {k: False for k in (
            "valid_json", "predicted_absent", "correct_abstention",
            "exact_answer_match", "valid_chunk_ids", "citation_aligned",
        )}
    else:
        answer = parsed.get("risposta")
        predicted_absent = normalize(answer) == normalize(ABSENT_ANSWER)
        result = {
            "valid_json": True,
            "predicted_absent": predicted_absent,
            "correct_abstention": (
                item["expected_behavior"] == "absent"
                and predicted_absent
                and parsed.get("fonte") is None
                and parsed.get("chunk_ids") == []
            ),
            "exact_answer_match": normalize(answer) == normalize(item["target"]["risposta"]),
            **check_citations(parsed, item["evidence_record"]),
        }
    result.update(_content(parsed, item))
    result["correct"] = (
        bool(result["content_match"] and result["citation_aligned"])
        if item["expected_behavior"] == "answer" else result["correct_abstention"]
    )
    return result


def _rate(rows: list[dict], key: str) -> dict:
    """Share of rows where `key` is true; rows where it is None (not applicable) are left out."""
    values = [r.get(key) for r in rows if r.get(key) is not None]
    hits = sum(bool(v) for v in values)
    return {"hits": hits, "n": len(values), "rate": round(hits / len(values), 4) if values else None}


def _accuracy(rows: list[dict]) -> dict:
    """Share of `correct`; a question that was not generated counts as wrong."""
    hits = sum(bool(r.get("correct")) for r in rows)
    return {"hits": hits, "n": len(rows), "rate": round(hits / len(rows), 4) if rows else None}


def _latency(rows: list[dict]) -> dict:
    secs = sorted(r["elapsed_seconds"] for r in rows if r.get("elapsed_seconds"))
    if not secs:
        return {}

    def pct(p: float) -> float:
        return round(secs[min(len(secs) - 1, int(p * len(secs)))], 2)

    tokens = sum(r.get("generated_tokens", 0) for r in rows)
    return {
        "mean_s": round(statistics.mean(secs), 2),
        "median_s": round(statistics.median(secs), 2),
        "p90_s": pct(0.90),
        "p95_s": pct(0.95),
        "max_s": round(secs[-1], 2),
        "mean_prompt_tokens": round(statistics.mean(r.get("prompt_tokens", 0) for r in rows), 1),
        "mean_generated_tokens": round(tokens / len(rows), 1),
        "generated_tokens_per_s": round(tokens / sum(secs), 2),
    }


def summarize(records: list[dict]) -> dict:
    """Aggregate of a predictions file. The first block keeps the keys of the saved run A summary."""
    generated = [r for r in records if r.get("status") == "ok"]
    absent = [r for r in generated if r["expected_behavior"] == "absent"]
    answered = [r for r in generated if r["expected_behavior"] == "answer"]
    summary = {
        "total": len(records),
        "generated": len(generated),
        "skipped_context": len(records) - len(generated),
        "valid_json": sum(r.get("valid_json", False) for r in generated),
        "correct_abstentions": sum(r.get("correct_abstention", False) for r in absent),
        "expected_abstentions": len(absent),
        "answered_with_valid_citations": sum(r.get("citation_aligned", False) for r in answered),
        "answerable_evaluated": len(answered),
        "total_inference_seconds": round(sum(r.get("elapsed_seconds", 0) for r in generated), 2),
    }
    if not any("correct" in r for r in generated):   # old records, not re-scored
        return summary
    all_answerable = [r for r in records if r["expected_behavior"] == "answer"]
    summary["accuracy"] = _accuracy(records)
    summary["accuracy_answerable"] = _accuracy(all_answerable)
    summary["accuracy_unanswerable"] = _accuracy([r for r in records if r["expected_behavior"] == "absent"])
    summary["content"] = {key: _rate(answered, key) for key in CONTENT_KEYS if key != "token_f1"}
    summary["content"]["mean_token_f1"] = (
        round(statistics.mean(r["token_f1"] for r in answered), 4) if answered else None)
    summary["accuracy_by_question_type"] = {
        qtype: _accuracy([r for r in records if r.get("question_type") == qtype])
        for qtype in sorted({r.get("question_type") for r in records})
    }
    summary["accuracy_by_retrieval"] = {
        "all_gold_retrieved": _accuracy([r for r in all_answerable if r["gold_fully_retrieved"]]),
        "gold_partly_missing": _accuracy([r for r in all_answerable if not r["gold_fully_retrieved"]]),
    }
    summary["latency"] = _latency(generated)
    return summary
