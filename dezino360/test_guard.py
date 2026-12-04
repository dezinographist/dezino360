"""Test scripts run only on the test workspace (owner, 4 Dec 2026, after 3 TEST emails reached a prospect from flamco):
demo.dezino360.com, and only while its email is caught by the catcher (Mailpit). On any other workspace, or if real email
is on, a test stops before it writes anything. Every Hub test script that writes records calls require_test_site() right
after connecting.
"""

import frappe

TEST_SITE = "demo.dezino360.com"


def real_email(conf=None, accounts=None):
	"""Why real email is on for this workspace ("" = it isn't): an SMTP server other than the catcher in its config, or an
	enabled outgoing Email Account with one."""
	conf = frappe.conf if conf is None else conf
	catcher = str(conf.get("dezino360_mail_catcher") or "mailpit").strip().lower()
	server = str(conf.get("mail_server") or "").strip().lower()
	if server and server != catcher:
		return f"its mail server is {server}"
	if accounts is None:
		accounts = frappe.get_all("Email Account", filters={"enable_outgoing": 1}, fields=["name", "smtp_server"])
	for a in accounts:
		smtp = str(a.get("smtp_server") or "").strip().lower()
		if smtp and smtp != catcher:
			return f"the outgoing email account {a.get('name')} sends through {smtp}"
	return ""


def refusal(site=None, conf=None, accounts=None):
	"""Why a test may not run here ("" = it may)."""
	site = site or frappe.local.site
	if site != TEST_SITE:
		return f"{site} is not the test workspace ({TEST_SITE})"
	return real_email(conf, accounts)


def require_test_site(script="this test"):
	why = refusal()
	if why:
		print(f"REFUSED  {script} runs only on {TEST_SITE} with its email caught. Here: {why}. Nothing was changed.", flush=True)
		try:
			frappe.destroy()
		finally:
			raise SystemExit(3)
	print(f"INFO  test workspace check: {frappe.local.site}, email caught (no real email)", flush=True)
