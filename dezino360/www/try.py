import frappe
from frappe.utils import cint

no_cache = 1


def get_context(context):
	"""The public "Try it" page of a DEMO workspace (owner, 1 Dec 2026). Anywhere else: a plain "not found"."""
	if not cint(frappe.conf.get("dezino360_demo")):
		raise frappe.DoesNotExistError
	s = frappe.get_cached_doc("Dezino360 Settings")
	context.no_breadcrumbs = 1
	context.business_name = s.business_name or "Sample business"
	context.title = f"Try it | {context.business_name} (demo)"
	context.logo = s.booking_logo
	context.privacy_url = s.privacy_url
	context.booking_url = s.booking_url
	context.turnstile_site_key = s.turnstile_site_key
	context.metatags = {"robots": "noindex, nofollow"}
