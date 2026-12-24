"""Create the "ai-assistant" API user and print an RPC API key marker line.

Run inside "odoo shell". The key is printed once as "APIKEY=...", so pipe the
output to a file with restricted permissions and never commit it.
Also sets the language of admin and the API user to Italian.
"""
group_ids = [
    env.ref("base.group_user").id,                       # internal user
    env.ref("sales_team.group_sale_salesman_all_leads").id,  # Sales: all documents (implies CRM user)
    env.ref("account.group_account_invoice").id,         # Invoicing: billing
]
field = "group_ids" if "group_ids" in env["res.users"]._fields else "groups_id"
user = env["res.users"].with_context(no_reset_password=True).create(
    {
        "name": "AI Assistant",
        "login": "ai-assistant",
        "email": "ai-assistant@arredo-demo.example.com",
        "lang": "it_IT",
        field: [(6, 0, group_ids)],
    }
)
env.ref("base.user_admin").lang = "it_IT"
key = env["res.users.apikeys"].with_user(user).sudo()._generate("rpc", "demo-chat", None)
env.cr.commit()
print("APIKEY=" + key)
