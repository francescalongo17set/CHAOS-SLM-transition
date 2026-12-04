"""Checks of the answer-writer data step and of the committed runs.

Stdlib only, no GPU: runs in the root `pytest -q`.
The expected hashes are the files used on Kaggle for the saved Qwen LoRA
(train) and for every reported test number (eval inputs).
"""
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from build_data import (  # noqa: E402
    EXCLUDED_IDS, QA_DIR, build_eval_record, build_training_pairs, read_jsonl,
)
from evaluate import summarize  # noqa: E402
from score import rescore  # noqa: E402

LW = HERE.parents[2]
TRAIN_SHA = "38b4647bf048d7469a54f66ac50470a600ff05a0f83659e13cc6c2d2cb390ff1"
EVAL_TEST_SHA = "4054c9ecb272b46359be43a5f89a420abcf7de3b3cd10f3e8fa04734f4b06df2"


def _sha(rows):
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _qa(split):
    return read_jsonl(QA_DIR / split / "qa.jsonl")


def test_training_pairs_match_the_saved_qwen_training_file():
    excluded = set(json.loads(EXCLUDED_IDS.read_text(encoding="utf-8")))
    rows = build_training_pairs(_qa("train"), excluded)
    assert len(rows) == 746
    assert _sha(rows) == TRAIN_SHA


def test_test_prompts_match_the_saved_kaggle_inputs():
    rows = [build_eval_record(q) for q in _qa("test")]
    assert len(rows) == 493
    assert _sha(rows) == EVAL_TEST_SHA


def test_splits_do_not_share_questions():
    train, val, test = ({q["question"] for q in _qa(s)} for s in ("train", "validation", "test"))
    assert not train & val and not train & test and not val & test


def test_committed_summaries_are_reproducible_from_predictions():
    for summary_path in LW.glob("*/runs/*/summary_test.json"):
        predictions = [p for p in summary_path.parent.glob("*.jsonl") if "validation" not in p.name]
        assert len(predictions) == 1, summary_path.parent
        rescored = rescore(read_jsonl(predictions[0]))
        assert summarize(rescored) == json.loads(summary_path.read_text(encoding="utf-8")), summary_path


def test_numbers_are_compared_in_one_format():
    from evaluate import numbers
    assert numbers("massimo 50.000 Euro, 2,5%") == {"50000", "2.5"}
    assert numbers("50000 euro") <= numbers("fino a 50.000 Euro")


def test_metric_ceiling_on_the_gold_answers():
    """The gold answers themselves, scored as model output: the best a model can reach.

    404 of the 437 test questions with full evidence: in 33 gold answers the key fact is
    reworded, so the strict string check misses it. Keep this number in the README.
    """
    from evaluate import assess
    items = [build_eval_record(q) for q in _qa("test")]
    full = [i for i in items if i["expected_behavior"] == "absent" or i["gold_fully_retrieved"]]
    scores = [assess(json.dumps(i["target"], ensure_ascii=False), i)["correct"] for i in full]
    assert (sum(scores), len(scores)) == (404, 437)


def test_neighbours_add_adjacent_chunks_and_trimming_keeps_retrieved():
    from neighbors import expand, load_corpus, neighbours, trim_to_fit
    from prompt import build_prompt

    corpus = load_corpus()
    items = [build_eval_record(qa) for qa in _qa("validation")]
    recovered = 0
    for item in items:
        retrieved = [str(c["chunk_id"]) for c in item["evidence_record"]]
        evidence, added = expand(item["evidence_record"], corpus)
        ids = [str(c["chunk_id"]) for c in evidence]
        assert len(ids) == len(set(ids))                                   # no chunk twice
        assert [i for i in ids if i in set(retrieved)] == retrieved        # retrieved order kept
        assert set(ids) == set(retrieved) | set(added)
        assert all(any(n in neighbours(r, corpus) for r in retrieved) for n in added)
        short, kept = trim_to_fit(evidence, added, lambda e: len(e) <= 5)
        assert [str(c["chunk_id"]) for c in short] == retrieved and kept == []
        gold = set(map(str, item["support"].get("gold_chunk_ids") or []))
        if item["expected_behavior"] == "answer" and not item["gold_fully_retrieved"]:
            recovered += bool(gold) and gold <= set(ids)
        assert build_prompt(item["question"], evidence).count("CHUNK ID:") == len(ids)
    assert recovered == 12   # of the 17 validation questions with gold partly missing
