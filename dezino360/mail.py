"""Every email this app sends goes through send() (owner, 4 Dec 2026). On a demo workspace that is how the fence tells the
app's own emails (instant reply, alerts, bookings, contracts, call emails) from the ones Frappe sends by itself (task
assigned, mentions, comments, energy points...), which a demo keeps in the catcher (demo.route_email)."""

import frappe


def send(**kwargs):
	"""frappe.sendmail, marked as this app's own email while it is queued (the queue is written before this returns)."""
	before = frappe.flags.get("d360_app_email")
	frappe.flags.d360_app_email = True
	try:
		return frappe.sendmail(**kwargs)
	finally:
		frappe.flags.d360_app_email = before
