"""Fake Odoo and fake model router: they replace urllib.request.urlopen, so no network is used."""
import io
import json
import urllib.error

SALE_ORDERS = [
    {"id": 1, "partner_id": [10, "Rossi Srl"], "amount_total": 1000.0},
    {"id": 2, "partner_id": [11, "Bianchi Spa"], "amount_total": 5000.0},
    {"id": 3, "partner_id": [10, "Rossi Srl"], "amount_total": 4500.5},
    {"id": 4, "partner_id": [12, "Verdi Snc"], "amount_total": 200.0},
]
INVOICES = [
    {"id": 1, "name": "INV/2026/0001", "partner_id": [10, "Rossi Srl"], "invoice_date_due": "2026-10-02",
     "amount_residual": 1200.0},
    {"id": 2, "name": "INV/2026/0002", "partner_id": [11, "Bianchi Spa"], "invoice_date_due": "2026-09-01",
     "amount_residual": 300.25},
    {"id": 3, "name": "INV/2026/0003", "partner_id": [12, "Verdi Snc"], "invoice_date_due": "2026-10-20",
     "amount_residual": 0.0},
]


class FakeNetwork:
    """Answers Odoo JSON-2 and /v1/chat/completions requests. llm_replies: list of messages or exceptions."""

    def __init__(self, llm_replies=(), failing_models=()):
        self.requests = []  # (url, body) of every request
        self.llm_replies = list(llm_replies)
        self.failing_models = set(failing_models)

    def urlopen(self, request, timeout=None):
        body = json.loads(request.data) if request.data else None
        self.requests.append((request.full_url, body))
        url = request.full_url
        if url.endswith("/sale.order/search_read"):
            return self.reply(SALE_ORDERS)
        if url.endswith("/account.move/search_read"):
            return self.reply(INVOICES)
        if url.endswith("/res.company/search_read"):
            return self.reply([{"id": 1, "name": "Arredo Demo Srl"}])
        if url.endswith("/crm.lead/create"):
            return self.reply([42])
        if url.endswith("/chat/completions"):
            if body["model"] in self.failing_models:
                raise urllib.error.URLError("model down")
            reply = self.llm_replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return self.reply({"choices": [{"message": reply}]})
        raise urllib.error.URLError(f"unexpected url {url}")

    @staticmethod
    def reply(payload):
        return io.BytesIO(json.dumps(payload).encode())

    def odoo_creates(self):
        return [r for r in self.requests if r[0].endswith("/create")]


def tool_call(name, arguments="{}", call_id="c1"):
    return {"role": "assistant", "content": None,
            "tool_calls": [{"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}]}
