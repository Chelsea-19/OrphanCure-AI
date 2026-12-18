import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from evidence_review.contracts import compile_tasks, evaluate, compare, fingerprint, parse_json
from evidence_review.__main__ import review_with_gemini


class Checks(unittest.TestCase):
    def setUp(self):
        self.packet = {"t": {"pmid": "11", "statement": "Item A was blue."},
                       "u": {"pmid": "22", "statement": "Item B was green."}}
        self.tasks = compile_tasks(self.packet, {"11": "We observed blue items."})

    def result(self, reviewer="a", **updates):
        d = dict(label="SUPPORTED", scope="DIRECT", quote="blue items")
        d.update(updates)
        return evaluate(self.tasks, {"t": {"fingerprint": fingerprint(self.tasks["t"]),
                                           "decision": d}}, reviewer)

    def test_redacted(self):
        result = self.result()
        self.assertEqual(result["rows"]["t"]["span"], [12, 22])
        self.assertNotIn("blue", json.dumps(result))
        self.assertEqual(result["statuses"], {"RECORDED": 1, "NO_ABSTRACT": 1})

    def test_empty_and_made_up_quotes(self):
        self.assertEqual(self.result(quote="")["rows"]["t"]["status"], "MISSING_QUOTE")
        self.assertEqual(self.result(quote="never seen")["rows"]["t"]["status"], "QUOTE_MISMATCH")
        self.assertEqual(self.result(quote="", label="INDETERMINATE", scope="UNCLEAR")
                         ["rows"]["t"]["status"], "RECORDED")

    def test_scope(self):
        self.assertEqual(self.result(scope="NARROWER")["rows"]["t"]["status"], "SCOPE_REVIEW")
        self.assertEqual(self.result(label="UNVERIFIED")["rows"]["t"]["status"], "INVALID_FORMAT")
        self.assertEqual(self.result(debug="leak")["rows"]["t"]["status"], "INVALID_FORMAT")

    def test_mask(self):
        with self.assertRaises(ValueError):
            compile_tasks({"t": dict(self.packet["t"], mode="full")}, {})
        with self.assertRaises(ValueError):
            parse_json('{"label":"SUPPORTED","label":"UNSUPPORTED"}')
        with self.assertRaises(ValueError):
            evaluate(self.tasks, {"x": {}}, "a")

    def test_input_drift(self):
        a = self.result()
        self.tasks["t"]["abstract"] += " New source."
        with self.assertRaises(ValueError):
            compare(a, self.result("b"))
        self.assertEqual(evaluate(self.tasks, {"t": {"fingerprint": "old", "decision": {}}}, "a")
                         ["rows"]["t"]["status"], "STALE_INPUT")

    def test_comparison(self):
        a = self.result()
        with self.assertRaises(ValueError):
            compare(a, self.result())
        result = compare(a, self.result("b", scope="BACKGROUND"))
        self.assertEqual(result["disagreement_ids"], ["t"])
        self.assertEqual(result["unpaired_ids"], ["u"])
        self.assertEqual(result["label_scope_agreement"], 0)
        self.assertIsNone(compare(a, evaluate(self.tasks, {}, "b"))["label_scope_agreement"])

    def test_budget(self):
        with self.assertRaises(ValueError):
            review_with_gemini(self.tasks, "candidate", 1)

    @patch.dict(os.environ, {"GEMINI_API_KEY": "placeholder"})
    @patch("google.genai.Client")
    def test_sdk_contract_no_network(self, client):
        call = client.return_value.interactions.create
        call.return_value = SimpleNamespace(output_text=json.dumps(dict(label="SUPPORTED",
            quote="blue items", scope="DIRECT")), model_version="fixture-v1")
        report = review_with_gemini(self.tasks, "fixture", 2)
        self.assertEqual(report["statuses"]["RECORDED"], 1)
        self.assertEqual(report["model_versions"]["t"], "fixture-v1")
        call.assert_called_once()
        self.assertFalse(call.call_args.kwargs["store"])
        self.assertEqual(set(json.loads(call.call_args.kwargs["input"])), {"abstract", "statement", "pmid"})
        self.assertIn("label", call.call_args.kwargs["response_format"]["schema"]["properties"])
        client.return_value.close.assert_called_once()

    @patch.dict(os.environ, {"GEMINI_API_KEY": "placeholder"})
    @patch("google.genai.Client")
    def test_transport_errors_are_not_support_labels(self, client):
        client.return_value.interactions.create.side_effect = TimeoutError("sensitive")
        report = review_with_gemini(self.tasks, "fixture", 2)
        self.assertEqual(report["provider_errors"], {"t": "TimeoutError"})
        self.assertEqual(report["rows"]["t"]["status"], "MISSING_REVIEW")
        self.assertNotIn("sensitive", json.dumps(report))
