"""A small client for Odoo 19's official JSON-2 API (POST /json/2/<model>/<method>).

Only the models, methods and fields in ALLOWED can be used. Anything else is
refused before any HTTP request is made.
"""
import datetime
import http.client
import json
import urllib.error
import urllib.request

# (model, method) -> the field names that may be read, written or used in a filter.
ALLOWED = {
    ("sale.order", "search_read"): {"partner_id", "amount_total", "state"},
    ("account.move", "search_read"): {"name", "partner_id", "invoice_date_due", "amount_residual",
                                      "move_type", "state", "payment_state"},
    ("res.company", "search_read"): {"name"},
    ("crm.lead", "create"): {"name", "partner_name", "email_from", "expected_revenue"},
}


class OdooError(Exception):
    """An Odoo call was refused or failed. The message is safe to show to the user."""


class Odoo:
    def __init__(self, url, db, api_key, timeout=15):
        self.url = url.rstrip("/")
        self.db = db
        self._key = api_key
        self.timeout = timeout
        self.calls = []  # every call made, shown in the UI under "Dettagli tecnici"

    def _call(self, model, method, body):
        """Check the allowlist, then POST one JSON-2 request and return the decoded answer."""
        allowed = ALLOWED.get((model, method))
        if allowed is None:
            raise OdooError(f"Operazione non consentita: {model}.{method}")
        if method == "create":
            fields = set()
            for vals in body["vals_list"]:  # check the fields of every record to be created
                fields |= set(vals)
            fields = sorted(fields)
        else:
            fields = list(body.get("fields", []))
        domain = body.get("domain", [])
        used = set(fields) | {leaf[0] for leaf in domain if isinstance(leaf, list)}
        if used - allowed:
            raise OdooError(f"Campi non consentiti su {model}: {', '.join(sorted(used - allowed))}")
        self.calls.append({"model": model, "method": method, "domain": domain, "fields": fields})

        request = urllib.request.Request(
            f"{self.url}/json/2/{model}/{method}",
            data=json.dumps(body).encode(),
            headers={"Authorization": f"bearer {self._key}", "X-Odoo-Database": self.db,
                     "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            try:
                message = str(json.load(error).get("message", ""))[:200]
            except (ValueError, AttributeError):
                message = ""  # not a JSON body; Odoo's "debug" traceback is never shown
            message = message.replace(self._key, "***") if self._key else message
            raise OdooError(f"Odoo ha risposto {error.code}. {message}".strip()) from None
        except (OSError, http.client.HTTPException):  # refused, timed out or cut off
            raise OdooError("Odoo non è raggiungibile in questo momento.") from None

    def company_name(self):
        rows = self._call("res.company", "search_read", {"domain": [], "fields": ["name"], "limit": 1})
        return rows[0]["name"] if rows else ""

    def top_customers(self, limit=5):
        """Confirmed sale orders, summed per customer, biggest total first.

        state "sale" = confirmed order (Odoo 17+ has no "done" state; locking is a separate flag).
        amount_total includes tax. Summing in Python keeps it readable; with many orders an
        aggregate on the Odoo side (formatted_read_group) would be the better choice.
        """
        orders = self._call("sale.order", "search_read",
                            {"domain": [["state", "=", "sale"]], "fields": ["partner_id", "amount_total"]})
        totals = {}  # keyed by partner id: two customers can share a name
        for order in orders:
            partner_id, partner_name = order["partner_id"]  # a many2one comes back as [id, name]
            row = totals.setdefault(partner_id, {"name": partner_name, "total": 0.0, "orders": 0})
            row["total"] += order["amount_total"]
            row["orders"] += 1
        rows = sorted(totals.values(), key=lambda row: row["total"], reverse=True)[:limit]
        for row in rows:
            row["total"] = round(row["total"], 2)
        return {"type": "top_customers", "currency": "EUR", "rows": rows}

    def overdue_invoices(self, today=None):
        """Posted customer invoices, not fully paid, whose due date is before today.

        Same idea as Odoo's own "Overdue" filter. "in_payment" (paid, waiting for the bank
        reconciliation) is left out on purpose: the customer has already paid.
        """
        today = today or datetime.date.today()
        domain = [["move_type", "=", "out_invoice"], ["state", "=", "posted"],
                  ["payment_state", "in", ["not_paid", "partial"]],
                  ["invoice_date_due", "<", today.isoformat()]]
        fields = ["name", "partner_id", "invoice_date_due", "amount_residual"]
        rows = []
        for invoice in self._call("account.move", "search_read", {"domain": domain, "fields": fields}):
            if invoice["amount_residual"] <= 0:  # safety net: nothing left to collect
                continue
            due = datetime.date.fromisoformat(invoice["invoice_date_due"])
            rows.append({"number": invoice["name"],
                         "customer": invoice["partner_id"][1] if invoice["partner_id"] else "",
                         "due": due.isoformat(), "days_late": (today - due).days,
                         "amount": invoice["amount_residual"]})
        rows.sort(key=lambda row: row["days_late"], reverse=True)
        total = round(sum(row["amount"] for row in rows), 2)
        return {"type": "overdue_invoices", "currency": "EUR", "count": len(rows), "total": total, "rows": rows}

    def preview_lead(self, name, partner_name="", email_from="", expected_revenue=0):
        """Validate a new lead and return its clean fields. Nothing is written to Odoo here."""
        texts = {"name": name, "partner_name": partner_name, "email_from": email_from}
        for key, value in texts.items():
            if not isinstance(value, str) or len(value.strip()) > 120:
                raise ValueError(f"Il campo {key} deve essere un testo di massimo 120 caratteri.")
            texts[key] = value.strip()
        if len(texts["name"]) < 3:
            raise ValueError("Il titolo del lead deve avere almeno 3 caratteri.")
        email = texts["email_from"]
        if email and ("@" not in email or " " in email):
            raise ValueError("L'indirizzo email non è valido.")
        if isinstance(expected_revenue, bool) or not isinstance(expected_revenue, (int, float)):
            raise ValueError("Il ricavo atteso deve essere un numero.")
        if not 0 <= expected_revenue <= 10_000_000:
            raise ValueError("Il ricavo atteso deve essere tra 0 e 10.000.000.")
        return {**texts, "expected_revenue": round(float(expected_revenue), 2)}

    def create_lead(self, fields):
        """Create the crm.lead (validated again) and return its id, name and web URL."""
        clean = self.preview_lead(**fields)
        new_ids = self._call("crm.lead", "create", {"vals_list": [clean]})
        record_id = new_ids[0]
        return {"model": "crm.lead", "id": record_id, "name": clean["name"],
                "url": f"{self.url}/odoo/crm.lead/{record_id}"}
