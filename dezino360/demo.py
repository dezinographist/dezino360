"""DEMO workspaces (owner, 1 Dec 2026): a workspace a prospect can try live. Made by hub-new-demo, which sets
these keys in the site's own site_config.json:
    dezino360_demo          1 (this site is a demo; nothing here applies to any other site)
    dezino360_demo_allow    the email allow-list: the prospect's address(es) and grow@dezino360.com
    dezino360_demo_created  the date it was made (expiry is the owner's call; nothing is ever deleted here)
    dezino360_demo_industry the industry its sample content was written for

Email is real but fenced: an email goes through Amazon SES only when this site sends through SES AND every
recipient is on the allow-list. Anything else goes to the Mailpit catcher, decided per email when it is queued.
"""

import json
from datetime import timedelta

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_to_date, cint, get_datetime, get_url, now_datetime

from dezino360 import demo_content

CATCHER_ACCOUNT = "Demo mail catcher"
SES_HOST = "email-smtp.us-east-1.amazonaws.com"
SENDER_ADDRESS = "Dezino360 (sender of this demo), 91 King William St, Adelaide SA 5000, Australia"


def is_demo():
	return bool(cint(frappe.conf.get("dezino360_demo")))


def allow_list():
	raw = frappe.conf.get("dezino360_demo_allow") or []
	if isinstance(raw, str):
		raw = raw.split(",")
	return {str(e).strip().lower() for e in raw if str(e).strip()}


def ses_on():
	return (frappe.conf.get("mail_server") or "").strip() == SES_HOST


# ---- the email fence -----------------------------------------------------------------------------


def route_email(doc, method=None):
	"""Email Queue before_insert, on demo sites only: SES only when every recipient is allow-listed."""
	if not is_demo():
		return
	to = [(r.recipient or "").strip().lower() for r in (doc.get("recipients") or [])]
	if ses_on() and to and all(t in allow_list() for t in to):
		doc.email_account = None  # the site's own sending account (SES, from its site config)
		return
	doc.email_account = ensure_catcher()


def ensure_catcher():
	"""An outgoing account that only ever reaches the Mailpit catcher (the guard allows nothing else)."""
	if not frappe.db.exists("Email Account", CATCHER_ACCOUNT):
		catcher = frappe.conf.get("dezino360_mail_catcher") or "mailpit"
		frappe.get_doc(
			{
				"doctype": "Email Account",
				"email_account_name": CATCHER_ACCOUNT,
				"email_id": "demo-catcher@mail.dezino360.com",
				"enable_incoming": 0,
				"enable_outgoing": 1,
				"default_outgoing": 0,
				"smtp_server": catcher,
				"smtp_port": 1025,
				"use_tls": 0,
				"use_ssl_for_outgoing": 0,
				"no_smtp_authentication": 1,
			}
		).insert(ignore_permissions=True)
	return CATCHER_ACCOUNT


# ---- the public "Try it" page's form (/try) --------------------------------------------------------


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=10, seconds=60 * 60)
def try_lead(full_name=None, email=None, phone=None, city=None, message=None, consent=None, turnstile=None, website=None):
	"""The /try form: Turnstile checked on the server, then the lead goes through the same intake as the
	website's (so the instant reply, the new-lead alert and the booking link all behave as for a client)."""
	if not is_demo():
		raise frappe.PermissionError(_("Not available here."))
	if website:  # the hidden field only bots fill in
		return {"ok": True}
	from dezino360.booking import turnstile_ok
	from dezino360.intake import Refused, log, save_lead

	if not turnstile_ok(turnstile):
		frappe.throw(_("Please complete the quick check and try again."))
	first, _sp, last = (full_name or "").strip().partition(" ")
	ticked = str(consent).lower() in ("1", "true", "on", "yes")
	data = {
		"source": "Website Form",
		"first_name": first,
		"last_name": last,
		"email": email,
		"phone": phone,
		"city": city,
		"message": message,
		"consent": ticked,
		"market": "North America",
		"first_touch_page": get_url("/try"),
	}
	if ticked:
		data["consent_at"] = now_datetime().isoformat()
	try:
		result, name = save_lead(data)
	except Refused as e:
		frappe.throw(_(e.reason))
	log("Accepted" if result == "created" else "Duplicate", f"demo /try page: {result}", "", b"", name)
	booking_url = frappe.db.get_single_value("Dezino360 Settings", "booking_url") or get_url("/book")
	return {"ok": True, "result": result, "booking_url": booking_url}


# ---- making the sample content (hub-new-demo) ----------------------------------------------------------


def _require_demo():
	if not is_demo():
		frappe.throw("This is not a demo workspace (dezino360_demo is not set in its site config).")


def seed(business, industry, prospect, turnstile_site_key="", logo=""):
	"""Sample leads, notes, bookings and two deals; the settings, texts and receptionist facts. Re-run safe:
	sample leads already there are left alone. Sends nothing (emails muted while it runs)."""
	_require_demo()
	frappe.set_user("Administrator")
	frappe.flags.mute_emails = True
	site = frappe.local.site
	prospect = (prospect or "").strip().lower()

	ensure_catcher()
	from dezino360 import crm_setup
	from dezino360.install import brand

	crm_setup.apply()
	_assign_to(prospect, crm_setup.ASSIGNMENT_RULE)  # new leads (samples too) go to the prospect
	made = _sample_leads(industry)
	_sample_bookings("Asia/Kolkata" if demo_content.is_burners(industry) else "America/Chicago")
	deals = _sample_deals(industry)
	_settings(business, industry, prospect, site, turnstile_site_key, logo)
	brand()  # the sidebar says "<business> · Demo"
	frappe.db.commit()
	frappe.flags.mute_emails = False
	return {"site": site, "sample_leads_made": made, "deals": deals, **info()}


def _assign_to(user, rule):
	if not (frappe.db.exists("Assignment Rule", rule) and frappe.db.exists("User", user)):
		return
	doc = frappe.get_doc("Assignment Rule", rule)
	if [u.user for u in doc.users] != [user]:
		doc.set("users", [{"user": user}])
		doc.save(ignore_permissions=True)


def _settings(business, industry, prospect, site, turnstile_site_key, logo):
	s = frappe.get_single("Dezino360 Settings")
	loc = demo_content.locale(industry)
	values = {
		"business_name": business,
		"website": f"https://{site}/try",
		"sender_name": f"The {business} team",
		"booking_url": f"https://{site}/book",
		"postal_address": SENDER_ADDRESS,
		"privacy_url": "https://dezino360.com/privacy",
		"alert_to": prospect,
		"client_owner_email": prospect,
		"new_lead_alert": 1,
		"calendar_provider": "Test calendar (stand-in)",
		"booking_time_zone": "America/Chicago",
		"booking_days": "Mon,Tue,Wed,Thu,Fri",
		"booking_start": "08:00:00",
		"booking_end": "17:00:00",
		"meeting_minutes": 15,
		"gap_minutes": 0,
		"notice_hours": 1,
		"days_ahead": 14,
		"voice_language": loc["voice_language"],
		"voice_emergency_number": loc["emergency"],
		"voice_facts": demo_content.voice_facts(business, industry),
		**demo_content.booking(business, industry),
		**demo_content.texts(business, industry),
	}
	if demo_content.is_burners(industry):  # the Flamco demo (owner, 3 Dec 2026): B2B texts, English and Hindi
		values.update({"voice_facts": demo_content.burner_facts(business), **demo_content.burner_booking(business),
			**demo_content.burner_texts(business)})
	if logo:
		values["booking_logo"] = logo
	if turnstile_site_key:
		values["turnstile_site_key"] = turnstile_site_key
	s.update(values)
	s.save(ignore_permissions=True)
	# Switches after the texts are in (the settings page refuses empty or DRAFT texts). Follow-ups stay off:
	# the texts are there to show, and the prospect isn't emailed on days 4, 8 and 12 unless the owner ticks it.
	s.reload()
	s.update({"lead_emails_from": now_datetime(), "instant_reply": 1})
	if turnstile_site_key and frappe.conf.get("dezino360_turnstile_secret"):
		s.booking_enabled = 1
	s.save(ignore_permissions=True)


def _sample_leads(industry):
	rows, notes = demo_content.leads(industry)
	loc = demo_content.locale(industry)
	if demo_content.is_burners(industry):
		rows, notes = demo_content.BURNER_LEADS, demo_content.BURNER_NOTES
	made, now = 0, now_datetime()
	for n, row in enumerate(rows):
		first, last, city, source, status, need = row[:6]
		company = row[6] if len(row) > 6 else None
		email = f"sample-{first}.{last}@example.com".lower()
		if frappe.db.exists("CRM Lead", {"email": email}):
			continue
		lead = frappe.get_doc(
			{
				"doctype": "CRM Lead",
				"first_name": first,
				"last_name": f"{last} (Sample)",
				"email": email,
				"mobile_no": loc["phone"].format(100 + n),
				**({"organization": f"{company} (Sample)"} if company else {}),
				"source": source,
				"status": "New",
				"consent_to_contact": 0,
				"market": loc["market"],
				"city_state": city,
				"d360_instant_reply_sent": 1,
			}
		).insert(ignore_permissions=True)
		title = "Call summary" if source == "Phone" else "Message from the website"
		_note(lead.name, title, need)
		if first in notes:
			_note(lead.name, "Note", notes[first])
		if status != "New":
			try:
				if status == "Unqualified":
					frappe.db.set_value("CRM Lead", lead.name, {"lost_reason": "Other", "lost_notes": need})
				frappe.db.set_value("CRM Lead", lead.name, "status", status)
			except Exception:
				frappe.log_error(title=f"Demo: status {status} not set on a sample lead")
		when = add_to_date(now, hours=-((len(rows) - n) * 17 + n % 5))  # spread over the last ~10 days
		frappe.db.set_value("CRM Lead", lead.name, {"creation": when, "modified": when}, update_modified=False)
		made += 1
	return made


def _note(lead, title, text):
	frappe.get_doc(
		{
			"doctype": "FCRM Note",
			"title": title,
			"content": frappe.utils.escape_html(text),
			"reference_doctype": "CRM Lead",
			"reference_docname": lead,
		}
	).insert(ignore_permissions=True)


def _sample_bookings(zone="America/Chicago"):
	"""One stand-in booking for each sample lead at Meeting Booked, on the next weekdays at 9, 10 and 11 (Central)."""
	import pytz

	tz = pytz.timezone(zone)
	booked = frappe.get_all(
		"CRM Lead", filters={"status": "Meeting Booked", "email": ["like", "sample-%@example.com"]},
		fields=["name", "first_name", "last_name", "email", "mobile_no"], order_by="creation asc",
	)
	day = now_datetime().date()
	for hour, lead in zip((9, 10, 11), booked):
		if frappe.db.exists("Dezino360 Booking", {"lead": lead.name}):
			continue
		day = day + timedelta(days=1)
		while day.weekday() >= 5:
			day = day + timedelta(days=1)
		start = tz.localize(get_datetime(f"{day} {hour}:00:00")).astimezone(pytz.utc).replace(tzinfo=None)
		frappe.get_doc(
			{
				"doctype": "Dezino360 Booking",
				"start_utc": start,
				"end_utc": start + timedelta(minutes=15),
				"status": "Booked",
				"lead": lead.name,
				"full_name": f"{lead.first_name} {lead.last_name}",
				"email": lead.email,
				"phone": lead.mobile_no,
				"visitor_time_zone": zone,
				"calendar_provider": "Test calendar (stand-in)",
				"notes": "Sample booking.",
				"reminder_24h": "Skipped",
				"reminder_1h": "Skipped",
			}
		).insert(ignore_permissions=True)


def _sample_deals(industry=""):
	"""The Qualified sample leads become deals (Frappe CRM's own conversion); B2B demos get SAMPLE values in their currency."""
	made = []
	loc = demo_content.locale(industry)
	if loc["currency"]:
		try:
			frappe.db.set_single_value("FCRM Settings", "currency", loc["currency"])
		except Exception:
			pass
	try:
		from crm.fcrm.doctype.crm_lead.crm_lead import convert_to_deal
	except Exception:
		return made
	for name in frappe.get_all(
		"CRM Lead", filters={"status": "Qualified", "email": ["like", "sample-%@example.com"]}, pluck="name"
	):
		if frappe.db.exists("CRM Deal", {"lead": name}):
			continue
		try:
			deal = convert_to_deal(lead=name)
			made.append(deal)
			first = frappe.db.get_value("CRM Lead", name, "first_name")
			if loc["deal_values"].get(first):
				frappe.db.set_value("CRM Deal", deal, {"deal_value": loc["deal_values"][first],
					**({"currency": loc["currency"]} if frappe.get_meta("CRM Deal").has_field("currency") else {})})
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title="Demo: a sample deal could not be made")
	return made


# ---- the list of demos (hub-demo-list) --------------------------------------------------------------


def info():
	return {
		"demo": is_demo(),
		"created": frappe.conf.get("dezino360_demo_created"),
		"industry": frappe.conf.get("dezino360_demo_industry"),
		"allow": sorted(allow_list()),
		"sends_through_ses": ses_on(),
		"leads": frappe.db.count("CRM Lead"),
		"sample_leads": frappe.db.count("CRM Lead", {"email": ["like", "sample-%@example.com"]}),
		"business": frappe.db.get_single_value("Dezino360 Settings", "business_name"),
	}


def print_info():
	print(json.dumps(info(), default=str))


def voice_on():
	"""hub-demo-phone: the demo's receptionist on (the settings page checks it is linked and has its facts)."""
	_require_demo()
	s = frappe.get_single("Dezino360 Settings")
	if not cint(s.voice_enabled):
		s.voice_enabled = 1
		s.save(ignore_permissions=True)
		frappe.db.commit()
	return {"voice_enabled": 1, "business": s.business_name}
