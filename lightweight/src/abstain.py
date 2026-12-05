"""Detects that the answer writer abstained. The format is the one the writer is trained on (lightweight/fine-tuning/common/prompt.py):
{"risposta": "Non indicato nei documenti.", "fonte": null, "chunk_ids": []}"""
import json

ABSENT_ANSWER = "Non indicato nei documenti."  # same text as ABSENT_ANSWER in fine-tuning/common/prompt.py (a test checks it)


def _norm(s: str) -> str:
    return " ".join(s.lower().split()).rstrip(".")


def is_abstention(raw: str) -> bool:
    """True when the writer's raw output says the evidence is not enough. Unparseable output is NOT an abstention (it is a format failure)."""
    try:
        d = json.loads(raw)
    except (ValueError, TypeError):
        return False
    if not isinstance(d, dict) or not isinstance(d.get("risposta"), str):
        return False
    return _norm(d["risposta"]) == _norm(ABSENT_ANSWER)
