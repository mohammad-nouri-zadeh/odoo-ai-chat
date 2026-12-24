import datetime
import unittest
from unittest import mock

from odoo_api import Odoo, OdooError
from tests.fakes import FakeNetwork


class OdooApiTests(unittest.TestCase):
    def setUp(self):
        self.net = FakeNetwork()
        patcher = mock.patch("urllib.request.urlopen", self.net.urlopen)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.odoo = Odoo("http://odoo.test", "demo", "secret-key")

    def test_allowlist_refuses_before_any_http_call(self):
        with self.assertRaises(OdooError):
            self.odoo._call("res.users", "search_read", {"domain": [], "fields": ["login"]})
        with self.assertRaises(OdooError):
            self.odoo._call("sale.order", "unlink", {"ids": [1]})
        with self.assertRaises(OdooError):  # allowed model, field not on the list
            self.odoo._call("sale.order", "search_read", {"domain": [], "fields": ["note"]})
        with self.assertRaises(OdooError):  # field hidden in the filter
            self.odoo._call("sale.order", "search_read", {"domain": [["user_id", "=", 1]], "fields": ["state"]})
        with self.assertRaises(OdooError):
            self.odoo._call("crm.lead", "create", {"vals_list": [{"name": "x", "user_id": 1}]})
        self.assertEqual(self.net.requests, [])
        self.assertEqual(self.odoo.calls, [])

    def test_top_customers_sums_per_partner_and_sorts(self):
        result = self.odoo.top_customers()
        self.assertEqual(result["type"], "top_customers")
        self.assertEqual(result["currency"], "EUR")
        self.assertEqual(result["rows"], [
            {"name": "Rossi Srl", "total": 5500.5, "orders": 2},
            {"name": "Bianchi Spa", "total": 5000.0, "orders": 1},
            {"name": "Verdi Snc", "total": 200.0, "orders": 1}])
        self.assertEqual(len(self.odoo.top_customers(limit=1)["rows"]), 1)
        self.assertEqual(self.odoo.calls[0]["model"], "sale.order")
        self.assertEqual(self.odoo.calls[0]["domain"], [["state", "=", "sale"]])

    def test_overdue_invoices_filter_and_days_late(self):
        result = self.odoo.overdue_invoices(today=datetime.date(2026, 11, 2))
        self.assertEqual(result["count"], 2)  # the fully paid one (residual 0) is left out
        self.assertEqual(result["total"], 1500.25)
        self.assertEqual([r["number"] for r in result["rows"]], ["INV/2026/0002", "INV/2026/0001"])
        self.assertEqual(result["rows"][0]["days_late"], 62)
        self.assertEqual(result["rows"][1], {"number": "INV/2026/0001", "customer": "Rossi Srl",
                                             "due": "2026-10-02", "days_late": 31, "amount": 1200.0})
        domain = self.net.requests[0][1]["domain"]
        self.assertIn(["invoice_date_due", "<", "2026-11-02"], domain)
        self.assertIn(["move_type", "=", "out_invoice"], domain)
        self.assertIn(["state", "=", "posted"], domain)

    def test_lead_validation(self):
        ok = self.odoo.preview_lead(" Tavoli ufficio ", "Rossi Srl", "m.rossi@example.com", 2500)
        self.assertEqual(ok, {"name": "Tavoli ufficio", "partner_name": "Rossi Srl",
                              "email_from": "m.rossi@example.com", "expected_revenue": 2500.0})
        bad_inputs = [dict(name="ab"), dict(name="x" * 121), dict(name=5), dict(name="Lead", email_from="no-at"),
                      dict(name="Lead", expected_revenue=-1), dict(name="Lead", expected_revenue="100"),
                      dict(name="Lead", expected_revenue=True), dict(name="Lead", expected_revenue=10**9)]
        for kwargs in bad_inputs:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.odoo.preview_lead(**kwargs)
        self.assertEqual(self.net.requests, [])

    def test_create_lead_returns_record_url(self):
        record = self.odoo.create_lead({"name": "Sedie sala riunioni", "partner_name": "Verdi Snc"})
        self.assertEqual(record, {"model": "crm.lead", "id": 42, "name": "Sedie sala riunioni",
                                  "url": "http://odoo.test/odoo/crm.lead/42"})
        url, body = self.net.requests[0]
        self.assertEqual(url, "http://odoo.test/json/2/crm.lead/create")
        self.assertEqual(body["vals_list"][0]["partner_name"], "Verdi Snc")

    def test_unreachable_odoo_gives_a_clear_error(self):
        odoo = Odoo("http://odoo.test", "demo", "secret-key")
        with mock.patch("urllib.request.urlopen", side_effect=OSError("refused")):
            with self.assertRaisesRegex(OdooError, "non è raggiungibile"):
                odoo.company_name()


if __name__ == "__main__":
    unittest.main()
