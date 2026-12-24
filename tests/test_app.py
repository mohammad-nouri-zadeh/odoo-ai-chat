import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

import app
import assistant
from tests.fakes import FakeNetwork

HEADER = {"X-Requested-With": "odoo-ai-chat", "Content-Type": "application/json"}


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.Handler.log_message = lambda *args: None  # keep test output clean
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        data = response.read()
        conn.close()
        return response.status, data

    def test_post_without_header_is_forbidden(self):
        status, data = self.request("POST", "/api/cancel", json.dumps({"id": "x"}), {"Content-Type": "application/json"})
        self.assertEqual(status, 403)
        self.assertIn("error", json.loads(data))

    def test_big_body_is_rejected(self):
        status, data = self.request("POST", "/api/ask", "x" * (33 * 1024), HEADER)
        self.assertEqual(status, 413)

    def test_negative_length_is_rejected(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        conn.putrequest("POST", "/api/cancel")
        for key, value in {**HEADER, "Content-Length": "-1"}.items():
            conn.putheader(key, value)
        conn.endheaders()
        self.assertEqual(conn.getresponse().status, 413)
        conn.close()

    def test_foreign_host_is_refused(self):  # a DNS-rebinding page would send its own host name
        status, _ = self.request("GET", "/api/status", headers={"Host": "evil.example:8095"})
        self.assertEqual(status, 403)
        status, _ = self.request("POST", "/api/cancel", json.dumps({"id": "x"}), {**HEADER, "Host": "evil.example"})
        self.assertEqual(status, 403)

    def test_traversal_is_blocked(self):
        for path in ["/static/../app.py", "/static/%2e%2e/app.py", "/static/..%2F.env", "/static/%2Fetc%2Fpasswd"]:
            with self.subTest(path=path):
                status, data = self.request("GET", path)
                self.assertEqual(status, 404)
                self.assertNotIn(b"import", data)

    def test_status(self):
        net = FakeNetwork()
        with mock.patch("urllib.request.urlopen", net.urlopen), mock.patch.object(assistant, "ai_available", return_value=True):
            status, data = self.request("GET", "/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data), {"odoo": True, "ai": True, "company": "Arredo Demo Srl",
                                            "currency": "EUR", "odoo_version": "19.0"})

    def test_status_when_odoo_is_down(self):
        with mock.patch("urllib.request.urlopen", side_effect=OSError("down")):
            status, data = self.request("GET", "/api/status")
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(data)["odoo"])
        self.assertFalse(json.loads(data)["ai"])

    def test_direct_top_customers(self):
        with mock.patch("urllib.request.urlopen", FakeNetwork().urlopen):
            status, data = self.request("GET", "/api/direct/top_customers")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["rows"][0]["name"], "Rossi Srl")

    def test_confirm_writes_once(self):
        net = FakeNetwork()
        pending = assistant.add_pending({"name": "Lead demo", "partner_name": "", "email_from": "", "expected_revenue": 0.0})
        body = json.dumps({"id": pending["id"]})
        with mock.patch("urllib.request.urlopen", net.urlopen):
            first = self.request("POST", "/api/confirm", body, HEADER)
            second = self.request("POST", "/api/confirm", body, HEADER)
        self.assertEqual(first[0], 200)
        self.assertEqual(json.loads(first[1])["record"]["id"], 42)
        self.assertEqual(second[0], 404)
        self.assertFalse(json.loads(second[1])["ok"])
        self.assertEqual(len(net.odoo_creates()), 1)

    def test_ask_validates_question(self):
        status, _ = self.request("POST", "/api/ask", json.dumps({"question": "x" * 501}), HEADER)
        self.assertEqual(status, 400)
        status, _ = self.request("POST", "/api/ask", "[1, 2]", HEADER)
        self.assertEqual(status, 400)

    def test_unknown_route(self):
        status, data = self.request("GET", "/api/nope")
        self.assertEqual(status, 404)
        self.assertIn("error", json.loads(data))


if __name__ == "__main__":
    unittest.main()
