"""The chat loop: the model may call three tools; writing to Odoo always waits for a human click."""
import http.client
import json
import os
import secrets
import threading
import time
import urllib.request

from odoo_api import OdooError

SYSTEM_PROMPT = (
    "Sei l'assistente di un'azienda che usa Odoo. Rispondi in italiano, in modo breve e professionale, "
    "in testo semplice senza Markdown. Per ogni domanda sui dati usa sempre gli strumenti. Non inventare "
    "numeri: cita solo i numeri restituiti dagli strumenti. Per creare un lead usa propose_lead: il lead "
    "viene scritto in Odoo solo dopo che l'utente clicca \"Conferma\", quindi digli di controllare e "
    "confermare. Azienda, email e ricavo sono facoltativi: se mancano, prepara comunque il lead senza chiederli. Se la richiesta non riguarda clienti, fatture o lead, rifiuta con gentilezza.")
NO_ARGS = {"type": "object", "properties": {}}
LEAD_ARGS = {"type": "object", "required": ["name"], "properties": {
    "name": {"type": "string", "description": "Titolo breve del lead"},
    "partner_name": {"type": "string", "description": "Nome dell'azienda cliente"},
    "email_from": {"type": "string", "description": "Email del contatto"},
    "expected_revenue": {"type": "number", "description": "Ricavo atteso in euro"}}}
TOOLS = [  # there is deliberately no "confirm" tool: only /api/confirm writes to Odoo
    {"type": "function", "function": {"name": "top_customers", "parameters": NO_ARGS,
                                      "description": "I 5 clienti con il fatturato più alto (ordini confermati)."}},
    {"type": "function", "function": {"name": "overdue_invoices", "parameters": NO_ARGS,
                                      "description": "Le fatture cliente scadute e non pagate."}},
    {"type": "function", "function": {"name": "propose_lead", "parameters": LEAD_ARGS,
                                      "description": "Prepara un nuovo lead CRM da far confermare all'utente."}}]
LABELS = {"top_customers": "Migliori clienti", "overdue_invoices": "Fatture scadute",
          "propose_lead": "Lead preparato, in attesa di conferma"}
LATE = ("Ho letto i dati da Odoo, ma il modello AI non ha completato la risposta in tempo. "
        "I dati sono qui sotto.")
LATE_LEAD = ("Ho preparato il lead, ma il modello AI non ha completato la risposta in tempo: "
             "controlla i dati qui sotto e premi «Conferma».")
OFFLINE = ("Al momento l'assistente AI non è raggiungibile. Puoi comunque vedere i dati "
           "direttamente da Odoo con i pulsanti qui sotto.")
PENDING_SECONDS = 600
MODEL_TIMEOUT = 12  # seconds per model call; a stalled call falls through to the next model
ANSWER_BUDGET = 50  # seconds for a whole answer, below the page's own 120 s limit
_pending = {}  # id -> {"fields": ..., "created": ...}; shared by all request threads
_lock = threading.Lock()


class LLMError(Exception):
    """No model in LLM_MODELS gave a usable answer."""


def add_pending(fields):
    pending_id = secrets.token_urlsafe(16)
    with _lock:
        _pending[pending_id] = {"fields": fields, "created": time.time()}
    summary = f"Nuovo lead «{fields['name']}»" + (f" per {fields['partner_name']}" if fields["partner_name"] else "")
    return {"id": pending_id, "summary": summary, "fields": fields, "expires_in": PENDING_SECONDS}


def take_pending(pending_id):
    """Remove and return the fields of a pending lead, or None if unknown or expired (usable once)."""
    with _lock:
        item = _pending.pop(pending_id, None)
    if item is None or time.time() - item["created"] > PENDING_SECONDS:
        return None
    return item["fields"]


def cancel_pending(pending_id):
    with _lock:
        _pending.pop(pending_id, None)


def call_llm(messages, deadline):
    """Ask each model in LLM_MODELS in turn; return the first answer message."""
    for model in os.environ.get("LLM_MODELS", "").split(","):
        seconds_left = deadline - time.monotonic()
        if seconds_left < 2:
            break  # out of time for this answer
        body = {"model": model.strip(), "messages": messages, "tools": TOOLS, "stream": False}
        headers = {"Authorization": f"Bearer {os.environ.get('LLM_KEY', '')}", "Content-Type": "application/json"}
        try:
            request = urllib.request.Request(os.environ.get("LLM_URL", ""), json.dumps(body).encode(), headers)
            with urllib.request.urlopen(request, timeout=min(MODEL_TIMEOUT, seconds_left)) as response:
                return json.load(response)["choices"][0]["message"]
        except (OSError, http.client.HTTPException, ValueError, KeyError, IndexError, TypeError):
            continue  # unreachable, timed out, cut off, rate limited or malformed: try the next model
    raise LLMError()


def run_tool(odoo, name, args):
    """Run one tool. Returns (result for the model, data item for the UI or None, pending or None)."""
    if name == "top_customers":
        result = odoo.top_customers()
        return result, result, None
    if name == "overdue_invoices":
        result = odoo.overdue_invoices()
        return result, result, None
    if name == "propose_lead":
        pending = add_pending(odoo.preview_lead(**args))
        return {"status": "in attesa della conferma dell'utente", "lead": pending["fields"]}, None, pending
    return {"error": f"Strumento sconosciuto: {name}"}, None, None


def ask(odoo, question, history):
    """Answer one question. Returns {answer, ai, steps, data, pending} as in the API contract."""
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    for item in history[-10:]:  # the browser sends the history, so keep only plain user/assistant text
        if isinstance(item, dict) and item.get("role") in ("user", "assistant") and isinstance(item.get("content"), str):
            messages.append({"role": item["role"], "content": item["content"][:2000]})
    messages.append({"role": "user", "content": question})
    steps, data, pending = [], [], None
    deadline = time.monotonic() + ANSWER_BUDGET
    for _ in range(4):  # at most 4 model rounds per question
        try:
            message = call_llm(messages, deadline)
        except LLMError:
            # Tools may already have run: say so, and keep their cards and the pending lead.
            if pending:
                answer = LATE_LEAD
            elif steps:
                answer = LATE
            else:
                answer = OFFLINE
            return {"answer": answer, "ai": False, "steps": steps, "data": data, "pending": pending}
        if not message.get("tool_calls"):
            return {"answer": message.get("content") or "", "ai": True, "steps": steps, "data": data, "pending": pending}
        messages.append({"role": "assistant", "content": message.get("content"), "tool_calls": message["tool_calls"]})
        for call in message["tool_calls"]:
            function = call.get("function") or {}
            name = function.get("name", "")
            started = time.monotonic()
            first_call = len(odoo.calls)  # to show only the Odoo calls made by this tool
            try:
                args = json.loads(function.get("arguments") or "{}")
                result, item, new_pending = run_tool(odoo, name, args)
                ok = "error" not in result
            except (OdooError, ValueError, TypeError) as error:  # bad arguments or Odoo failure
                result = {"error": str(error)}
                item, new_pending, ok = None, None, False
            if item:  # replace an earlier card of the same type with the newest one
                data = [d for d in data if d["type"] != item["type"]] + [item]
            if new_pending:
                pending = new_pending
            steps.append({"tool": name, "label": LABELS.get(name, name), "ok": ok,
                          "ms": int((time.monotonic() - started) * 1000), "calls": odoo.calls[first_call:]})
            messages.append({"role": "tool", "tool_call_id": call.get("id", ""),
                             "content": json.dumps(result, ensure_ascii=False)})
    return {"answer": "Non sono riuscito a completare la risposta. Riprova con una domanda più semplice.",
            "ai": True, "steps": steps, "data": data, "pending": pending}


def ai_available():
    """Quick check that the model router answers (GET /v1/models, 6 s)."""
    url = os.environ.get("LLM_URL", "").replace("/chat/completions", "/models")
    try:
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {os.environ.get('LLM_KEY', '')}"})
        with urllib.request.urlopen(request, timeout=6) as response:
            return response.status == 200
    except (OSError, http.client.HTTPException, ValueError):
        return False
