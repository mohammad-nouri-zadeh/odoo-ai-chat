# Odoo AI chat

![The chat has prepared a sales lead and waits for a person to press Conferma before writing it to Odoo](docs/chat.png)

*Screenshot from the built-in mock mode, with fictional data.*

A small Italian chat assistant on top of a **local Odoo 19** with fictional data.
It can answer three kinds of request:

- "Chi sono i 5 migliori clienti?" (confirmed sale orders, summed per customer)
- "Quali fatture sono scadute?" (posted customer invoices, unpaid or partly paid, past their due date)
- "Crea un lead per …" (prepares a new CRM lead)

All business data in the demo database is fictional. Everything runs on `127.0.0.1`.

## How it talks to Odoo

It uses Odoo 19's official **JSON-2 API** (`POST /json/2/<model>/<method>` with an API key).
It is **not an MCP server** and not an MCP connector: just a plain HTTP client.
`odoo_api.py` holds an allowlist of the models, methods and fields the three features need;
any other call is refused before an HTTP request is made.

## The confirm-before-write rule

The model can only *propose* a lead. `propose_lead` stores the fields as a pending action
(in memory, random id, valid for 10 minutes, usable once) and nothing is written to Odoo.
There is no "confirm" tool the model could call. The lead is created only when a person
clicks **Conferma** in the page, which calls `POST /api/confirm`.

## Files

| File | What it does |
|---|---|
| `odoo_api.py` | JSON-2 client: allowlist, one HTTP method, the three business functions |
| `assistant.py` | Tool-calling loop for any OpenAI-compatible `/v1/chat/completions` endpoint; pending actions |
| `app.py` | Local web server (standard library `http.server`) with the JSON API and the static page |
| `static/` | The web page and self-hosted fonts with their OFL licences |
| `tests/` | Unit tests with a fake Odoo and a fake model (no network) |

Standard library only: no packages to install.

## Run it

```bash
cp .env.example .env      # then fill in ODOO_API_KEY and LLM_KEY
python3 app.py            # http://127.0.0.1:8095
python3 -m unittest discover -s tests -t .
```

The models in `LLM_MODELS` are tried in order; if one fails or takes more than 12 s, the next is used.
A whole answer has a 50 s budget.
If none answers, the page says so and offers buttons that read the data straight from Odoo
(`/api/direct/top_customers`, `/api/direct/overdue_invoices`).

## API

- `GET /api/status`
- `POST /api/ask` `{"question", "history"}` → `{answer, ai, steps, data, pending}`
- `POST /api/confirm` `{"id"}` / `POST /api/cancel` `{"id"}`
- `GET /api/direct/top_customers`, `GET /api/direct/overdue_invoices`

Every POST needs the header `X-Requested-With: odoo-ai-chat`; bodies over 32 KB are refused.
Requests whose `Host` is not `127.0.0.1:<port>` or `localhost:<port>` are refused (DNS rebinding).

## Try it without Odoo or a model

`seed/` creates the fictional company in an empty Odoo 19 database. To see only the interface, open
http://127.0.0.1:8095/?mock=1: the answers are canned and nothing leaves the page.

Built with the help of AI coding agents.

## In italiano

Demo locale: una chat in italiano collegata a un Odoo 19 locale con dati di fantasia.
Risponde su migliori clienti e fatture scadute e prepara nuovi lead CRM.
Usa l'API ufficiale JSON-2 di Odoo 19 (non è un server MCP).
L'assistente può solo *proporre* un lead: il lead viene scritto in Odoo soltanto quando
una persona clicca **Conferma**. Avvio: `python3 app.py`, poi http://127.0.0.1:8095.
