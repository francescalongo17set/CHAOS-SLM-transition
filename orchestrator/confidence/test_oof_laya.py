"""Tests for the fold plumbing (no GPU, no laya). Run with the local venv: .venv/bin/python -m unittest test_oof_laya"""
import json
import tempfile
import unittest

import oof_laya as O


class FoldTests(unittest.TestCase):
    def test_folds_partition_train_and_validation(self):
        folds, meta = O.load_folds()
        ids = [i for f in folds.values() for i in f]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids), {r.query_id for r in O.all_rows()})
        self.assertEqual(len(ids), meta["n_rows"])

    def test_families_never_straddle(self):
        folds, _ = O.load_folds()
        fam = {r.query_id: r.support["family"] for r in O.all_rows()}
        where = {}
        for k, f in folds.items():
            for i in f:
                self.assertEqual(where.setdefault(fam[i], k), k)

    def test_prepare_keeps_heldout_out_of_all_training_files(self):
        folds, _ = O.load_folds()
        rows = {r.query_id: r for r in O.all_rows()}
        with tempfile.TemporaryDirectory() as d:
            c = O.prepare(2, d)
            self.assertEqual(c["train"] + c["calibration"] + c["heldout"], len(rows))
            texts = {}
            for name in ("train", "calibration", "development"):
                texts[name] = [json.loads(line)["state"] for line in open(f"{d}/fold-2/data/{name}.jsonl")]
            held_states = {O.build_data.build_examples([rows[i]])[0].state for i in folds[2]}
            for name, ss in texts.items():
                self.assertFalse(held_states & set(ss), name)

    @unittest.skipUnless((O.FT / "runs/laya/laya-ft-multilingual-a/train_report.json").exists(), "shipped run not in this checkout")
    def test_recipe_matches_the_shipped_run(self):
        import train_laya
        shipped = json.loads((O.FT / "runs/laya/laya-ft-multilingual-a/train_report.json").read_text())["config"]
        self.assertEqual(json.loads(json.dumps(train_laya.CONFIG)), {k: shipped[k] for k in train_laya.CONFIG})
        self.assertEqual(O.EPOCHS, 4)


if __name__ == "__main__":
    unittest.main()
