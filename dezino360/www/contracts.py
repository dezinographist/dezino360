"""The workspace's contracts page (part F): /contracts, or /contracts?dt=CRM Lead&dn=<name> from a lead or deal."""

import frappe

from dezino360.contracts import WORKSPACE_ROLES

no_cache = 1


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=" + frappe.utils.quote(frappe.request.full_path)
		raise frappe.Redirect
	context.no_breadcrumbs = 1
	context.allowed = bool(WORKSPACE_ROLES & set(frappe.get_roles()))
	context.title = "Contracts | Dezino360"
	context.ref_dt = frappe.form_dict.get("dt") or ""
	context.ref_dn = frappe.form_dict.get("dn") or ""
	context.open_name = frappe.form_dict.get("c") or ""
	context.csrf_token = frappe.sessions.get_csrf_token()
	return context
