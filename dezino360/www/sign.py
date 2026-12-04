"""The signing page for a contract (part F): /sign?t=<private link key>. No login: the link from the email is the key."""

import frappe

from dezino360 import contracts

no_cache = 1


def get_context(context):
	context.no_breadcrumbs = 1
	context.csrf_token = frappe.sessions.get_csrf_token() if frappe.session.user != "Guest" else ""
	context.metatags = {"robots": "noindex, nofollow"}
	token = frappe.form_dict.get("t") or ""
	ctx = contracts.page_context(token)
	context.found = bool(ctx)
	if not ctx:
		context.title = "Document"
		return context
	doc = ctx["doc"]
	context.update(ctx)
	context.title = f"{doc.title} | {ctx['business']}"
	context.token = token
	context.can_sign = doc.status in ("Sent", "Viewed")
	context.require_code = bool(doc.require_code)
	return context
