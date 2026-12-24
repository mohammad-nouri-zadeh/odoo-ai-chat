"""Seed the fictional Italian demo database "arredo_demo".

Run it inside "odoo shell" on a database that already has the company set
(Arredo Demo S.r.l., EUR) and the modules sale_management, crm and account:

    odoo shell -d arredo_demo --no-http < seed_demo.py

Everything here is invented. "Today" is fixed to 2026-11-02 so the numbers
(overdue invoices, last 6 months of orders) are always the same.
Run it once on an empty database: it does not check for existing data.
"""
from datetime import date, datetime, timedelta

TODAY = date(2026, 11, 2)


def days_ago(n):
    return TODAY - timedelta(days=n)


# ---------------------------------------------------------------- products
# (name, price in EUR)
PRODUCTS = [
    ("Scrivania Lineare 160 cm", 329.0),
    ("Scrivania Regolabile in Altezza", 689.0),
    ("Sedia Operativa Ergonomica", 249.0),
    ("Poltrona Direzionale in Pelle", 459.0),
    ("Libreria Modulare", 279.0),
    ("Cassettiera 3 Cassetti", 149.0),
    ("Tavolo Riunioni 240 cm", 899.0),
]
product = {}
for name, price in PRODUCTS:
    product[name] = env["product.product"].create(
        {"name": name, "list_price": price, "sale_ok": True, "type": "consu"}
    )
P = [product[name] for name, _ in PRODUCTS]  # P[0] = desk, P[1] = standing desk ...

# --------------------------------------------------------------- customers
# (name, city, zip)
CUSTOMERS = [
    ("Studio Legale Bellandi", "Milano", "20122"),
    ("Tecnoserv Lombardia S.r.l.", "Bergamo", "24121"),
    ("Officine Rivalta S.p.A.", "Brescia", "25121"),
    ("Studio Commercialisti Ferrante", "Monza", "20900"),
    ("Agenzia Creativa Lumen", "Milano", "20154"),
    ("Clinica Dentale Sorriso Verde", "Pavia", "27100"),
    ("Logistica Adda S.r.l.", "Lodi", "26900"),
    ("Studio Tecnico Mauri & Associati", "Como", "22100"),
    ("Biotech Navigli S.r.l.", "Milano", "20144"),
    ("Cooperativa Sociale Orizzonti", "Cremona", "26100"),
    ("Hotel Lago Azzurro", "Varese", "21100"),
    ("Software House Pixelforno", "Mantova", "46100"),
]
customer = []
for i, (name, city, zipcode) in enumerate(CUSTOMERS):
    slug = "".join(ch for ch in name.lower() if ch.isalnum())[:14]
    customer.append(
        env["res.partner"].create(
            {
                "name": name,
                "company_type": "company",
                "street": "Via Esempio %d" % (i + 1),
                "city": city,
                "zip": zipcode,
                "country_id": env.ref("base.it").id,
                "email": "amministrazione@%s.example.com" % slug,
                "phone": "+39 02 0000 %04d" % (100 + i),
            }
        )
    )

# ------------------------------------------------------------ orders
# (customer index, days ago the order was placed, [(product index, qty)], invoice)
# invoice is one of:
#   None                   -> confirmed order, not invoiced yet
#   "paid"                 -> invoice posted and fully paid
#   ("overdue", d)         -> posted, unpaid, due d days ago
#   ("open", d)            -> posted, unpaid, due in d days
# For overdue/open invoices the order date is derived from the due date.
ORDERS = [
    # big customers first: 0 (Bellandi), 2 (Rivalta), 8 (Biotech), 1 (Tecnoserv), 4 (Lumen)
    (0, 170, [(6, 4), (3, 6)], "paid"),
    (0, 120, [(1, 8), (2, 10)], "paid"),
    (0, 0, [(1, 6), (4, 4)], ("overdue", 25)),
    (0, 0, [(6, 3), (2, 6)], ("open", 12)),
    (2, 160, [(6, 5), (1, 10)], "paid"),
    (2, 90, [(0, 12), (5, 12)], "paid"),
    (2, 0, [(1, 9), (3, 4)], ("overdue", 48)),
    (2, 12, [(4, 10)], None),
    (8, 140, [(1, 12), (2, 12)], "paid"),
    (8, 75, [(6, 3), (3, 3)], "paid"),
    (8, 0, [(1, 7)], ("overdue", 14)),
    (1, 150, [(0, 8), (2, 8)], "paid"),
    (1, 60, [(4, 6), (5, 8)], "paid"),
    (1, 0, [(1, 4), (2, 6)], ("open", 20)),
    (4, 130, [(2, 8), (0, 5)], "paid"),
    (4, 0, [(3, 4), (4, 4)], ("overdue", 33)),
    (4, 8, [(2, 3)], None),
    # smaller customers
    (3, 100, [(0, 3), (5, 3)], "paid"),
    (3, 0, [(2, 4)], ("open", 5)),
    (5, 80, [(2, 3), (4, 2)], "paid"),
    (5, 20, [(5, 4)], None),
    (6, 110, [(0, 4)], "paid"),
    (6, 0, [(5, 6)], ("overdue", 58)),
    (7, 50, [(3, 2), (4, 1)], "paid"),
    (7, 0, [(0, 2)], ("open", 18)),
    (9, 40, [(2, 2), (5, 2)], "paid"),
    (10, 30, [(4, 3), (2, 2)], "paid"),
    (10, 3, [(3, 2)], None),
    (11, 0, [(0, 2), (2, 2)], ("open", 27)),
    (11, 5, [(5, 3)], None),
]


def make_order(cust, order_date, lines):
    order = env["sale.order"].create(
        {
            "partner_id": cust.id,
            "order_line": [
                (0, 0, {"product_id": P[p].id, "product_uom_qty": qty}) for p, qty in lines
            ],
        }
    )
    order.action_confirm()
    order.date_order = order_date  # as a datetime at 10:00
    return order


def invoice_order(order, invoice_date, due_date):
    invoice = order._create_invoices()
    invoice.write(
        {
            "invoice_date": invoice_date,
            "invoice_payment_term_id": False,
            "invoice_date_due": due_date,
        }
    )
    invoice.action_post()
    return invoice


def pay(invoice, pay_date):
    wizard = (
        env["account.payment.register"]
        .with_context(active_model="account.move", active_ids=invoice.ids)
        .create({"payment_date": pay_date})
    )
    wizard._create_payments()


for cust_i, ago, lines, inv in ORDERS:
    if isinstance(inv, tuple):
        kind, d = inv
        if kind == "overdue":
            due = days_ago(d)
            order_day = due - timedelta(days=30)
        else:  # open: due in d days
            due = TODAY + timedelta(days=d)
            order_day = due - timedelta(days=30)
    else:
        order_day = days_ago(ago)
        due = order_day + timedelta(days=30)
    order = make_order(customer[cust_i], datetime(order_day.year, order_day.month, order_day.day, 10, 0), lines)
    if inv is not None:
        invoice = invoice_order(order, order_day, due)
        if inv == "paid":
            pay(invoice, min(order_day + timedelta(days=20), TODAY))

# ------------------------------------------------------------ CRM leads
stages = env["crm.stage"].search([], order="sequence, id")
LEADS = [
    # (title, company, contact, expected revenue, stage index, priority)
    ("Arredo nuova sede 30 postazioni", "Fondazione Aurora", "Marta Colombo", 24000, 0, "1"),
    ("Sale riunioni piano terra", "Studio Notarile Ricci", "Paolo Ricci", 6500, 0, "0"),
    ("Poltrone direzionali", "Banca Locale Ticino", "Elena Fumagalli", 9800, 1, "2"),
    ("Ufficio open space", "Startup Vela S.r.l.", "Andrea Villa", 15200, 1, "1"),
    ("Scrivanie regolabili per il team", "Agenzia Prisma", "Chiara Gatti", 11300, 2, "2"),
    ("Rinnovo reception", "Hotel Piazza Vecchia", "Luca Bianchi", 4200, 2, "1"),
    ("Fornitura aule formazione", "Accademia Digitale Nord", "Sara Pellegrini", 18700, 3, "3"),
    ("Cassettiere archivio", "Comune di Esempio", "Giorgio Sala", 2900, 0, "0"),
]
for title, company, contact, revenue, stage_i, prio in LEADS:
    env["crm.lead"].create(
        {
            "name": title,
            "type": "opportunity",
            "partner_name": company,
            "contact_name": contact,
            "email_from": "%s@%s.example.com"
            % (contact.split()[0].lower(), "".join(c for c in company.lower() if c.isalnum())[:12]),
            "expected_revenue": revenue,
            "stage_id": stages[min(stage_i, len(stages) - 1)].id,
            "priority": prio,
        }
    )

env.cr.commit()
print("SEED DONE")
