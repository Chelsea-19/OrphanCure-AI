import unittest
from evidence_review.scifact import load, evaluate_v2_attempt

class TestSource(unittest.TestCase):
    def test_digest(self):
        with self.assertRaises(ValueError):
            load(__file__)

    def test_corruption(self):
        task = dict(statement="Claim", abstract="Sample text.", source_id="1")
        for text,status in [("Sample text.", "CONTEXTUAL_QUOTE_MATCH"), ("Sample text. [corrupted]", "QUOTE_MISMATCH")]:
            out = evaluate_v2_attempt(task, parsed_decision=dict(label="UNSUPPORTED", scope="UNCLEAR", quote=text))
            self.assertIn(status, (out["quote_status"],out["failure_category"]))

