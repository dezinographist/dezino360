"""The Agency Console page (owner, 3 Dec 2026): app.dezino360.com/console, agency admins only. Data and actions come
from dezino360.console (state, request); see that module."""

import frappe

from dezino360.console import DAYS
from dezino360.languages import OFFERED
from dezino360.workspaces import has_app_permission

no_cache = 1


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=/console"
		raise frappe.Redirect
	if not has_app_permission():
		frappe.throw("The Agency Console is for agency admins only.", frappe.PermissionError)
	context.no_breadcrumbs = 1
	context.offered = OFFERED
	context.days = DAYS
	context.csrf_token = frappe.sessions.get_csrf_token()
	return context
