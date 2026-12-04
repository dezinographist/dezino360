"""Lead emails: the new-lead alert to the owner, the instant reply to the lead (day 0) and follow-ups
to the lead on day 4, 8 and 12.

All three are switched OFF by default (Dezino360 Settings) and stay off until the owner approves
them in writing: the alert is a send, and the follow-ups go to real people. Until a sending
service is chosen (phase 6), every email the Hub sends goes to the test mail catcher, which
never delivers; guard_email_account stops anyone adding a real outgoing mail account.
"""

from email.utils import formataddr

import hmac

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, get_datetime, get_url, now_datetime, time_diff_in_seconds

from dezino360 import mail

SETTINGS = "Dezino360 Settings"
FOLLOW_UP_DAYS = (4, 8, 12)
# A late step is sent only within this many days of its due day; older ones are skipped,
# so switching follow-ups on never sends a burst of old emails.
SEND_WINDOW_DAYS = 3
# Follow-ups stop as soon as a lead leaves these statuses (e.g. Meeting Booked).
FOLLOW_UP_STATUSES = ("New", "Contacted")
LEAD_FIELDS = [
	"name",
	"lead_name",
	"first_name",
	"email",
	"mobile_no",
	"source",
	"status",
	"plan_of_interest",
	"market",
	"consent_to_contact",
	"first_touch_page",
	"city_state",
	"utm_source",
	"utm_medium",
	"utm_campaign",
	"creation",
	"d360_follow_ups_sent",
	"d360_language",
]
# The instant reply isn't sent to leads added by hand, or to leads that arrive already booked
# (a booked caller has their confirmation; the Worker's rule too).
INSTANT_REPLY_STATUSES = ("New",)
INSTANT_REPLY_SKIP_SOURCES = ("Manual",)


def settings():
	return frappe.get_cached_doc(SETTINGS)


def reply_to(s):
	"""Replies from a lead go to the workspace's "Send alerts to" address (owner, 1 Dec 2026): the sending address
	(e.g. hello@mail.dezino360.com) has no mailbox, and every lead email says "just reply"."""
	return (s.alert_to or "").strip() or None


def lead_url(name):
	return get_url(f"/crm/leads/{name}")


# ---- new-lead alert (to the owner) -------------------------------------------------


def new_lead_alert(doc, method=None):
	"""CRM Lead after_insert."""
	s = settings()
	if not cint(s.new_lead_alert) or not s.alert_to:
		return
	if doc.flags.get("d360_junk_call"):  # a robocall's lead: listed in the daily junk-call email instead (voice.py)
		return
	if doc.flags.get("d360_voicemail"):  # a voicemail's lead: the Worker emails the owner itself (voicemail.py)
		return
	lead = frappe._dict({f: doc.get(f) for f in LEAD_FIELDS})
	mail.send(
		recipients=[s.alert_to],
		subject=_("New lead: {0} ({1})").format(lead.lead_name or lead.email, lead.source or _("no source")),
		template="d360_new_lead_alert",
		args={"lead": lead, "lead_url": lead_url(doc.name), "site": frappe.local.site},
		reference_doctype="CRM Lead",
		reference_name=doc.name,
	)


# ---- follow-ups (to the lead) ------------------------------------------------------


def follow_ups_ready(s=None):
	"""Follow-ups are on and every setting they show is filled in (postal address included)."""
	from dezino360.dezino360.doctype.dezino360_settings.dezino360_settings import FOLLOW_UP_FIELDS, is_filled

	s = s or settings()
	return bool(
		cint(s.follow_ups)
		and not cint(s.email_paused)  # the SES auto-pause (booking emails keep going)
		and s.lead_emails_from
		and all(is_filled(s.get(f)) for f in FOLLOW_UP_FIELDS)
	)


def emails_start(s=None):
	"""The switch time: only leads created from then on get the instant reply and follow-ups."""
	s = s or settings()
	return get_datetime(s.lead_emails_from) if s.lead_emails_from else None


# ---- instant reply (to the lead, day 0) -------------------------------------------


def instant_reply_ready(s=None):
	from dezino360.dezino360.doctype.dezino360_settings.dezino360_settings import INSTANT_REPLY_FIELDS, is_filled

	s = s or settings()
	return bool(
		cint(s.instant_reply)
		and not cint(s.email_paused)  # the SES auto-pause (booking emails keep going)
		and s.lead_emails_from
		and all(is_filled(s.get(f)) and "DRAFT" not in (s.get(f) or "") for f in INSTANT_REPLY_FIELDS)
	)


def instant_reply(doc, method=None):
	"""CRM Lead after_insert: one reply to the lead's own inquiry, with or without consent (owner,
	7 Nov 2026), only for leads created from the switch time on."""
	s = settings()
	if not instant_reply_ready(s) or not doc.get("email") or cint(doc.get("d360_instant_reply_sent")):
		return
	if doc.get("d360_email_status"):  # bounced or complained before (a repeat address)
		return
	if doc.get("status") not in INSTANT_REPLY_STATUSES or doc.get("source") in INSTANT_REPLY_SKIP_SOURCES:
		return
	if get_datetime(doc.creation) < emails_start(s):
		return
	lead = frappe._dict({f: doc.get(f) for f in LEAD_FIELDS})
	# In the lead's own language when the workspace has it and has written its texts in it (languages.py); else English.
	from dezino360 import languages

	code = languages.email_language(s, lead.d360_language)
	texts = languages.instant_reply_texts(s, code)
	if texts:
		subject, body, button, after = texts
		w = languages.words(code)
		send_lead_email(lead, subject, body, button, s, template="templates/emails/d360_instant_reply_i18n.html",
			after_button=after, extra={"lang": code, "hello": languages.esc_hello(code, lead.first_name),
			"regards": languages.esc(w["regards"]), "footer": w["footer_inquiry"].format(languages.esc(s.website))})
	else:
		send_lead_email(lead, s.ir_subject, s.ir_body, s.ir_button, s, template="templates/emails/d360_instant_reply.html",
			after_button=s.ir_after_button or "")
	frappe.db.set_value("CRM Lead", doc.name, "d360_instant_reply_sent", 1, update_modified=False)


def send_follow_ups(now=None):
	"""Hourly. `now` lets the tests pretend days have passed."""
	from dezino360 import listmonk_sync

	# Newsletter unsubscribes first, so nobody who has just left the newsletter gets a follow-up.
	# If Listmonk can't be read, this hour's follow-ups wait.
	try:
		listmonk_sync.sync_unsubscribes()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title="Dezino360: Listmonk unsubscribe sync failed; follow-ups held this hour")
		return []
	if not follow_ups_ready():
		return []
	now = frappe.utils.get_datetime(now) if now else now_datetime()
	# Only leads created from the switch time on (owner, 7 Nov 2026), and never a burst of old ones.
	oldest = max(add_to_date(now, days=-(FOLLOW_UP_DAYS[-1] + SEND_WINDOW_DAYS)), emails_start())
	leads = frappe.get_all(
		"CRM Lead",
		filters={
			"status": ["in", FOLLOW_UP_STATUSES],
			"converted": 0,
			"consent_to_contact": 1,
			"email": ["is", "set"],
			"d360_follow_ups_sent": ["<", len(FOLLOW_UP_DAYS)],
			"d360_email_status": ["is", "not set"],  # never after a hard bounce or a complaint
			"creation": [">=", oldest],
		},
		fields=LEAD_FIELDS,
	)
	sent = []
	for lead in leads:
		step = due_step(lead, now)
		if step:
			send_follow_up(lead, step)
			sent.append((lead.name, step))
	return sent


def due_step(lead, now):
	"""The follow-up (1, 2 or 3) to send now, or None."""
	age_days = time_diff_in_seconds(now, lead.creation) / 86400
	due = 0
	for step, day in enumerate(FOLLOW_UP_DAYS, start=1):
		if age_days >= day:
			due = step
	if not due or due <= cint(lead.d360_follow_ups_sent):
		return None
	if age_days >= FOLLOW_UP_DAYS[due - 1] + SEND_WINDOW_DAYS:
		return None
	return due


def unsubscribe_url(lead_name):
	from frappe.utils.verified_command import get_signed_params

	return get_url("/api/method/dezino360.alerts.unsubscribe?" + get_signed_params({"lead": lead_name}))


def send_follow_up(lead, step):
	s = settings()
	send_lead_email(lead, s.get(f"fu{step}_subject"), s.get(f"fu{step}_body"), s.get(f"fu{step}_button"), s)
	frappe.db.set_value("CRM Lead", lead.name, "d360_follow_ups_sent", step, update_modified=False)


def send_lead_email(lead, subject, body, button, s, template="templates/emails/d360_follow_up.html", after_button="", extra=None):
	"""One email to the lead: a follow-up (with the unsubscribe link) or the instant reply (its own layout)."""
	sender = formataddr((s.business_name, frappe.conf.get("auto_email_id") or s.alert_to))
	content = frappe.render_template(
		template,
		{
			"after_button": after_button,
			"lead": lead,
			"body": body,
			"button": button,
			"business_name": s.business_name,
			"website": s.website,
			"signature": s.sender_name,
			"booking_url": s.booking_url,
			"postal_address": " ".join((s.postal_address or "").split()),
			"unsubscribe_url": unsubscribe_url(lead.name),
			**(extra or {}),
		},
	)
	# Recorded on the lead first (its activity shows the email), then sent through the queue.
	# Frappe's own "Leave this conversation" link is left out: the email has its own
	# unsubscribe link, which also turns the lead's consent off.
	comm = frappe.get_doc(
		{
			"doctype": "Communication",
			"communication_type": "Communication",
			"communication_medium": "Email",
			"sent_or_received": "Sent",
			"subject": subject,
			"content": content,
			"sender": sender,
			"recipients": lead.email,
			"reference_doctype": "CRM Lead",
			"reference_name": lead.name,
		}
	).insert(ignore_permissions=True)
	mail.send(
		recipients=[lead.email],
		sender=sender,
		reply_to=reply_to(s),
		subject=subject,
		message=content,
		reference_doctype="CRM Lead",
		reference_name=lead.name,
		communication=comm.name,
		add_unsubscribe_link=0,
		# Follow-ups only (the instant reply has no unsubscribe link): turned into List-Unsubscribe headers below.
		email_headers={"D360-Unsubscribe": unsubscribe_url(lead.name)} if template.endswith("d360_follow_up.html") else None,
	)


def add_unsubscribe_headers(email_body):
	"""Frappe hook make_email_body_message (runs after custom headers are added): the follow-up's own signed
	unsubscribe link becomes List-Unsubscribe (with a mailto) and List-Unsubscribe-Post (one click, RFC 8058),
	which Gmail and Yahoo expect from bulk senders. The temporary X-D360-Unsubscribe header is removed."""
	msg = email_body.msg_root
	url = msg.get("X-D360-Unsubscribe")
	if not url:
		return
	del msg["X-D360-Unsubscribe"]
	from dezino360.ses import agency_alert_to

	email_body.set_header("List-Unsubscribe", f"<{url}>, <mailto:{agency_alert_to()}?subject=unsubscribe>")
	email_body.set_header("List-Unsubscribe-Post", "List-Unsubscribe=One-Click")


def _signed_link_ok():
	"""GET: Frappe's own check of the signed link. POST: the one-click unsubscribe of RFC 8058 (List-Unsubscribe-Post),
	which Frappe's check refuses because it allows only GET with no body: here the same signature is checked, and the
	body must be exactly List-Unsubscribe=One-Click."""
	from frappe.utils.verified_command import _sign_message, verify_request

	if frappe.request.method != "POST":
		return verify_request()
	query = frappe.safe_decode(frappe.request.query_string or b"")
	ok = False
	if "&_signature=" in query:
		params, given = query.split("&_signature=", 1)
		ok = hmac.compare_digest(given, _sign_message(params)) and frappe.form_dict.get("List-Unsubscribe") == "One-Click"
	if not ok:
		frappe.respond_as_web_page(_("Invalid Link"), _("This link is invalid or expired."))
	return ok


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
def unsubscribe(lead=None, **kwargs):
	"""The link in every follow-up: one click turns consent off, which stops the follow-ups. Mail apps' one-click
	unsubscribe (List-Unsubscribe-Post) POSTs to the same signed address."""
	if not _signed_link_ok():  # shows "Invalid Link" for a missing or changed signature
		return
	name = settings().business_name or _("us")
	if lead and frappe.db.exists("CRM Lead", lead):
		if frappe.db.get_value("CRM Lead", lead, "consent_to_contact"):
			frappe.db.set_value("CRM Lead", lead, {"consent_to_contact": 0, "consent_timestamp": None})
			frappe.get_doc("CRM Lead", lead).add_comment(
				"Info", _("Unsubscribed from follow-up emails with the link in an email.")
			)
			frappe.db.commit()
	frappe.respond_as_web_page(
		_("You're unsubscribed"),
		_("You won't get any more follow-up emails from {0}.").format(frappe.utils.escape_html(name)),
		indicator_color="green",
	)


# ---- only the mail catcher until a sending service is approved -------------------------


def guard_email_account(doc, method=None):
	"""Email Account validate: while `dezino360_mail_catcher` is set (common site config),
	outgoing mail may only go to that catcher."""
	catcher = frappe.conf.get("dezino360_mail_catcher")
	if catcher and cint(doc.enable_outgoing) and (doc.smtp_server or "").strip() != catcher:
		frappe.throw(
			_("Outgoing email can only go to the test mail catcher ({0}) until the owner approves a sending service.").format(
				catcher
			)
		)
