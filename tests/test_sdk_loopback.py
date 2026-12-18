"""Serialize a real SDK request into a local mock HTTP server, using synthetic data only."""
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from google import genai
from evidence_review.__main__ import review_with_gemini


class RequestTest(unittest.TestCase):
    def test_first_citation_wire(self):
        requests = []

        class Stub(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                answer = json.dumps({"label": "SUPPORTED", "scope": "DIRECT", "quote": "blue items"})
                raw = json.dumps({"id": "mock", "status": "completed", "model": "test",
                                  "steps": [{"type": "model_output", "content": [
                                      {"type": "text", "text": answer}]}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        with HTTPServer(("127.0.0.1", 0), Stub) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            make_client = genai.Client

            def local_client(api_key, http_options):
                http_options.base_url = "http://127.0.0.1:" + str(server.server_port)
                return make_client(api_key="fake", http_options=http_options)

            try:
                with patch.dict(os.environ, {"GEMINI_API_KEY": "fake", "NO_PROXY": "127.0.0.1"}, clear=True), \
                     patch("google.genai.Client", side_effect=local_client):
                    report = review_with_gemini({"task1": {"pmid": "1", "statement": "Items were blue.",
                                                         "abstract": "We saw blue items."}}, "test", 1)
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(report["provider_errors"], {})
        self.assertEqual(report["rows"]["task1"]["status"], "RECORDED")
        self.assertEqual(len(requests), 1)
        self.assertIs(requests[0]["store"], False)
        self.assertIn("schema", requests[0]["response_format"])
        self.assertNotIn("tools", requests[0])
