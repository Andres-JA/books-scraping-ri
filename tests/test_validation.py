"""Synthetic fixtures only; these are not results from Books to Scrape."""
import unittest
from src.validation import evaluate, paired_delta, FIELDS

S = [{"doc_id": str(i), "source_url": "https://example.test/catalogue/book/index.html"} for i in range(4)]
G = [{"doc_id": str(i), "available_stock": v} for i, v in enumerate([None, 0, None, 7])]
P = [{"doc_id": str(i), "available_stock": v} for i, v in enumerate([None, None, 3, 6])]


def eval_stock(pred=P, gold=G, **kwargs):
    return evaluate(S, gold, pred, fields=["available_stock"], expected_sample_size=4, **kwargs)


class ValidationTests(unittest.TestCase):
    def test_hand_calculated_fixture(self):
        g = eval_stock()["global"]
        self.assertEqual((g["correct"], g["omission"], g["wrong"], g["invented"]), (1, 1, 1, 1))
        self.assertEqual(g["evaluated"], 4)
        self.assertEqual(g["accuracy"], .25)
        self.assertEqual(g["present_accuracy"], 0)
        self.assertEqual(g["completeness_on_present"], .5)

    def test_alignment_and_extra_predictions(self):
        shuffled = list(reversed(P)) + [{"doc_id":"outside", "available_stock": 99}]
        self.assertEqual(eval_stock(shuffled)["global"], eval_stock()["global"])

    def test_missing_prediction_stays_in_denominator(self):
        r = eval_stock(P[:3])
        self.assertEqual(r["global"]["evaluated"], 4)
        self.assertEqual(r["global"]["omission"], 2)
        self.assertEqual(r["execution"]["missing_prediction_rows"], 1)
        self.assertEqual(r["execution"]["failed_documents"], 1)

    def test_gold_duplicate_and_incomplete_are_rejected(self):
        for gold in [G + [G[0]], G[:-1], [{**x} for x in G[:-1]] + [{"doc_id":"3"}]]:
            with self.assertRaises(ValueError):
                eval_stock(gold=gold)
        with self.assertRaises(ValueError):
            eval_stock(P + [P[0]])

    def test_unsupported_is_independent_of_invention_and_correctness(self):
        r = eval_stock(evidence={("2","available_stock"): True, ("3","available_stock"): False})["global"]
        self.assertEqual(r["invented"], 1)
        self.assertEqual(r["unsupported"], 1)
        self.assertEqual(r["unsupported_rate"], .5)
        r = eval_stock(evidence={("2","available_stock"): False})["global"]
        self.assertIsNone(r["unsupported_rate"])
        self.assertEqual(r["evidence_unknown"], 1)
        self.assertEqual(r["unsupported_rate_among_checked"], 1)

    def test_explicit_zero_not_null_and_invalid_predictions(self):
        pred = [{"doc_id":str(i), "available_stock": v} for i,v in enumerate(["", "0", -1, "7.5"])]
        r = eval_stock(pred)
        self.assertEqual(r["global"]["correct"], 2)
        self.assertEqual(r["global"]["wrong"], 1)
        self.assertEqual(r["global"]["invented"], 1)
        self.assertTrue(r["details"][2]["invalid_output"])

    def test_normalization_does_not_summarize_or_drop_leading_zeroes(self):
        gold = dict(zip(FIELDS, ["000123", "Música  y arte", "History", "Literal full description.", "3.50",
                                 "GBP", 3, 0, 0, "https://example.test/catalogue/img.jpg"]))
        pred = dict(gold, book_id="123", title="Mu\u0301sica y arte", category="history",
                    description="Literal summary.", price="3.5", currency="£",
                    available_stock="0",number_of_reviews="0",image_url="../img.jpg")
        result = evaluate(S[:1], [dict(doc_id="0",**gold)], [dict(doc_id="0",**pred)], expected_sample_size=1)
        self.assertEqual(result["global"]["evaluated"], 10)
        self.assertEqual(result["global"]["correct"], 7)
        self.assertEqual(result["by_field"]["book_id"]["wrong"], 1)
        self.assertEqual(result["by_field"]["description"]["wrong"], 1)

    def test_execution_latency_and_cost_coverage(self):
        ex = [{"doc_id":"0","status":"ok","elapsed_s":.2,"retries":0,"api_cost":0},
              {"doc_id":"1","status":"failed","elapsed_s":.6,"retries":2}]
        r = eval_stock(execution=ex)["execution"]
        self.assertEqual(r["failed_documents"], 1)
        self.assertEqual(r["latency_documents"], 2)
        self.assertAlmostEqual(r["median_latency_s"], .4)
        self.assertFalse(r["latency_complete"])
        self.assertEqual(r["cost_documents"], 1)
        self.assertEqual(r["mean_api_cost_recorded_documents"], 0)
        self.assertEqual(r["recorded_retries"], 2)

    def test_paired_delta_uses_same_gold(self):
        self.assertAlmostEqual(paired_delta(eval_stock(), eval_stock(G)), .75)
        new_gold = [dict(x) for x in G]
        new_gold[1]["available_stock"] = 5
        with self.assertRaises(ValueError):
            paired_delta(eval_stock(), eval_stock(gold=new_gold))

    def test_no_gold_present_means_metrics_not_applicable(self):
        result = eval_stock(gold=[{"doc_id":str(i),"available_stock":None} for i in range(4)])
        self.assertIsNone(result["global"]["present_accuracy"])
        self.assertIsNone(result["global"]["completeness_on_present"])


if __name__ == "__main__":
    unittest.main()
