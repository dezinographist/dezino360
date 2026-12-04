"""Amazon SES events into the Hub, and the auto-pause per workspace (docs/SES-PLAN.md, CUTOVER section 4).

How it fits together (the AWS pieces are in docs/SES-PLAN.md section 9):
- every email this site sends names its SES configuration set and carries its workspace tag
  (`add_ses_headers`, only once `dezino360_ses_configuration_set` is in this site's config);
- the configuration set publishes Delivery, Bounce and Complaint events to this workspace's SNS topic;
- SNS posts each one to POST https://<site>/api/method/dezino360.ses.notify.

The Hub accepts a message only if:
- its topic is this site's own (`dezino360_ses_topic_arn`);
- its AWS signature checks out: a SigningCertURL on sns.<region>.amazonaws.com, an amazonaws.com
  certificate, SignatureVersion 1 or 2;
- it hasn't been seen before (same SNS message ID).

Each event is kept as a "Dezino360 Email Event", one per recipient, and recorded on the lead. A hard
bounce or a complaint marks the lead "Bounced" / "Complained" and turns its consent off. Then the
30-day rates are checked against the owner's limits (10 Nov 2026), which can warn or pause.

A pause stops the instant reply and follow-ups. Booking emails keep going. Only a person resumes it.
"""

import base64
import json
import re
from urllib.parse import urlparse

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_to_date, cint, get_datetime, now_datetime

from dezino360 import mail

EVENT = "Dezino360 Email Event"
SETTINGS = "Dezino360 Settings"
WINDOW_DAYS = 30
# Owner, 10 Nov 2026. Rates are hard bounces (or complaints) per email SES tried (delivered + bounced).
BOUNCE_WARN, BOUNCE_WARN_MIN = 0.02, 3
BOUNCE_PAUSE, BOUNCE_PAUSE_MIN = 0.04, 5
COMPLAINT_WARN_MIN = 1
COMPLAINT_PAUSE, COMPLAINT_PAUSE_MIN = 0.001, 2
WARN_AGAIN_DAYS = 7
# Who signs the pause email to a client ("{sender name}, Dezino360"): us, not the client's business.
# A person's name can be set per server in site config (dezino360_agency_sender_name). [Decision]
AGENCY_SENDER_NAME = "The Dezino360 team"
SNS_HOST = re.compile(r"^sns\.[a-z0-9-]+\.amazonaws\.com$")
SIGNED_KEYS = {
	"Notification": ("Message", "MessageId", "Subject", "Timestamp", "TopicArn", "Type"),
	"SubscriptionConfirmation": ("Message", "MessageId", "SubscribeURL", "Timestamp", "Token", "TopicArn", "Type"),
	"UnsubscribeConfirmation": ("Message", "MessageId", "SubscribeURL", "Timestamp", "Token", "TopicArn", "Type"),
}


class Refused(Exception):
	def __init__(self, reason, status=403):
		super().__init__(reason)
		self.reason, self.status = reason, status


# ---- sending: the configuration set and workspace tag on every email ---------------------


def workspace_tag():
	return frappe.conf.get("dezino360_ses_workspace_tag") or frappe.local.site.split(".")[0]


def add_ses_headers(email_body):
	"""Frappe hook make_email_body_message: only once this site sends through SES."""
	config_set = frappe.conf.get("dezino360_ses_configuration_set")
	if config_set:
		email_body.set_header("X-SES-CONFIGURATION-SET", config_set)
		email_body.set_header("X-SES-MESSAGE-TAGS", f"workspace={workspace_tag()}")


# ---- receiving: SNS -> the Hub -------------------------------------------------------------


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=1200, seconds=60 * 60)
def notify():
	try:
		result = handle(frappe.request.get_data() or b"")
	except Refused as e:
		frappe.db.rollback()
		frappe.local.response["http_status_code"] = e.status
		return {"ok": False, "error": e.reason}
	frappe.db.commit()
	return {"ok": True, **result}


def handle(raw):
	try:
		msg = json.loads(raw)
	except ValueError:
		raise Refused("body is not JSON", 400)
	if not isinstance(msg, dict):
		raise Refused("body is not a JSON object", 400)
	topic = frappe.conf.get("dezino360_ses_topic_arn")
	if not topic:
		raise Refused("SES events are not set up on this site", 503)
	if msg.get("TopicArn") != topic:
		raise Refused("not this site's SNS topic", 403)
	verify_signature(msg)
	kind = msg.get("Type")
	if kind == "SubscriptionConfirmation":
		confirm_subscription(msg)
		return {"result": "subscribed"}
	if kind == "UnsubscribeConfirmation":
		frappe.log_error(title="Dezino360: SES events unsubscribed", message=f"Topic {topic}")
		return {"result": "noted"}
	if kind != "Notification":
		raise Refused("unknown message type", 400)
	if frappe.db.exists(EVENT, {"sns_message_id": msg.get("MessageId")}):
		return {"result": "duplicate"}
	try:
		event = json.loads(msg.get("Message") or "")
	except ValueError:
		raise Refused("the SES event is not JSON", 400)
	return record(event, msg.get("MessageId"))


def verify_signature(msg):
	from cryptography import x509
	from cryptography.hazmat.primitives import hashes
	from cryptography.hazmat.primitives.asymmetric import padding

	keys = SIGNED_KEYS.get(msg.get("Type"))
	if not keys:
		raise Refused("unknown message type", 400)
	version = str(msg.get("SignatureVersion") or "")
	digest = {"1": hashes.SHA1, "2": hashes.SHA256}.get(version)
	if not digest:
		raise Refused("unknown signature version", 403)
	text = "".join(f"{k}\n{msg[k]}\n" for k in keys if k in msg and msg[k] is not None)
	cert = x509.load_pem_x509_certificate(signing_cert(msg.get("SigningCertURL") or ""))
	names = [a.value for a in cert.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)]
	if not any(n == "sns.amazonaws.com" or n.endswith(".amazonaws.com") for n in names):
		raise Refused("the signing certificate is not Amazon's", 403)
	now = now_datetime()
	if not (cert.not_valid_before_utc.replace(tzinfo=None) <= now <= cert.not_valid_after_utc.replace(tzinfo=None)):
		raise Refused("the signing certificate is out of date", 403)
	try:
		cert.public_key().verify(base64.b64decode(msg.get("Signature") or ""), text.encode(), padding.PKCS1v15(), digest())
	except Exception:
		raise Refused("bad signature", 403)


def check_sns_url(url, what):
	u = urlparse(url)
	if u.scheme != "https" or not SNS_HOST.match(u.hostname or "") or u.username or u.port not in (None, 443):
		raise Refused(f"{what} is not on Amazon SNS", 403)
	return u


def signing_cert(url):
	"""Amazon's certificate (PEM bytes), fetched over HTTPS and kept for a day."""
	u = check_sns_url(url, "SigningCertURL")
	if not u.path.endswith(".pem"):
		raise Refused("SigningCertURL is not a certificate", 403)
	key = f"dezino360:sns-cert:{url}"
	pem = frappe.cache.get_value(key)
	if not pem:
		pem = fetch(url)
		frappe.cache.set_value(key, pem, expires_in_sec=86400)
	return pem if isinstance(pem, bytes) else pem.encode()


def fetch(url):
	import requests

	r = requests.get(url, timeout=10, allow_redirects=False)
	if r.status_code != 200:
		raise Refused(f"could not fetch from SNS (HTTP {r.status_code})", 502)
	return r.content


def confirm_subscription(msg):
	url = msg.get("SubscribeURL") or ""
	check_sns_url(url, "SubscribeURL")
	fetch(url)


# ---- one SES event ------------------------------------------------------------------------


def record(event, sns_id):
	mail = event.get("mail") or {}
	tags = mail.get("tags") or {}
	if (tags.get("workspace") or [None])[0] != workspace_tag():
		return {"result": "another workspace's event"}  # 200, so SNS doesn't retry it
	kind = event.get("eventType") or event.get("notificationType") or ""
	bounce, complaint = event.get("bounce") or {}, event.get("complaint") or {}
	if kind == "Bounce":
		recipients, bounce_type, when = [r.get("emailAddress") for r in bounce.get("bouncedRecipients") or []], bounce.get("bounceType"), bounce.get("timestamp")
	elif kind == "Complaint":
		recipients, bounce_type, when = [r.get("emailAddress") for r in complaint.get("complainedRecipients") or []], None, complaint.get("timestamp")
	elif kind == "Delivery":
		recipients, bounce_type, when = (event.get("delivery") or {}).get("recipients") or [], None, (event.get("delivery") or {}).get("timestamp")
	else:
		recipients, bounce_type, when = mail.get("destination") or [], None, mail.get("timestamp")
		kind = kind if kind == "Reject" else "Other"
	occurred = parse_time(when or mail.get("timestamp"))
	saved = 0
	for address in {(r or "").strip().lower() for r in recipients if r}:
		lead = frappe.db.get_value("CRM Lead", {"email": address})
		frappe.get_doc(
			{
				"doctype": EVENT,
				"occurred_at": occurred,
				"received_at": now_datetime(),
				"event_type": kind,
				"bounce_type": bounce_type,
				"recipient": address,
				"lead": lead,
				"ses_message_id": (mail.get("messageId") or "")[:140],
				"sns_message_id": sns_id,
				"detail": detail(kind, bounce, complaint)[:500],
			}
		).insert(ignore_permissions=True)
		saved += 1
		if lead and kind in ("Bounce", "Complaint"):
			mark_lead(lead, kind, bounce_type, occurred)
	state = check_limits() if kind in ("Bounce", "Complaint") else None
	return {"result": "recorded", "event": kind, "recipients": saved, "state": state}


def parse_time(value):
	try:
		return get_datetime(str(value).replace("T", " ").replace("Z", "")[:26])
	except Exception:
		return now_datetime()


def detail(kind, bounce, complaint):
	if kind == "Bounce":
		r = (bounce.get("bouncedRecipients") or [{}])[0]
		return f"{bounce.get('bounceType')} / {bounce.get('bounceSubType')}: {r.get('diagnosticCode') or r.get('status') or ''}"
	if kind == "Complaint":
		return f"Complaint ({complaint.get('complaintFeedbackType') or 'no feedback type'})"
	return ""


def mark_lead(lead, kind, bounce_type, occurred):
	"""Every bounce and complaint goes on the lead's record; a hard bounce or complaint also stops
	every instant reply and follow-up to it."""
	hard = kind == "Complaint" or bounce_type == "Permanent"
	if kind == "Complaint":
		text = _("Marked this email as spam (Amazon SES complaint, {0} UTC). No more instant replies or follow-ups.")
	elif hard:
		text = _("Email bounced: the address doesn't accept mail (hard bounce, {0} UTC). No more instant replies or follow-ups.")
	else:
		text = _("Email bounced for now (soft bounce, {0} UTC): counted only, nothing changed.")
	doc = frappe.get_doc("CRM Lead", lead)
	doc.add_comment("Info", text.format(occurred.strftime("%Y-%m-%d %H:%M")))
	if hard:
		frappe.db.set_value("CRM Lead", lead, {"d360_email_status": "Complained" if kind == "Complaint" else "Bounced",
			"consent_to_contact": 0, "consent_timestamp": None}, update_modified=False)


# ---- the 30-day rates, warning and auto-pause --------------------------------------------


def counts(now=None):
	now = get_datetime(now) if now else now_datetime()
	since = add_to_date(now, days=-WINDOW_DAYS)
	start = frappe.db.get_single_value(SETTINGS, "email_counted_from")
	if start and get_datetime(start) > since:
		since = get_datetime(start)
	base = {"occurred_at": ["between", [since, now]]}
	delivered = frappe.db.count(EVENT, {**base, "event_type": "Delivery"})
	bounced = frappe.db.count(EVENT, {**base, "event_type": "Bounce"})
	hard = frappe.db.count(EVENT, {**base, "event_type": "Bounce", "bounce_type": "Permanent"})
	complaints = frappe.db.count(EVENT, {**base, "event_type": "Complaint"})
	tried = delivered + bounced
	return frappe._dict(
		since=since, tried=tried, hard=hard, soft=bounced - hard, complaints=complaints,
		bounce_rate=(hard / tried) if tried else 0.0, complaint_rate=(complaints / tried) if tried else 0.0,
	)


def show_bounce(rate):
	return f"{rate * 100:.1f}%"


def show_complaint(rate):
	return f"{rate * 100:.2f}%"


def decide(c):
	"""(pause for bounces, pause for complaints, warn), from the UNROUNDED rates and the counts."""
	over_bounce = c.bounce_rate > BOUNCE_PAUSE and c.hard >= BOUNCE_PAUSE_MIN
	over_complaint = c.complaint_rate > COMPLAINT_PAUSE and c.complaints >= COMPLAINT_PAUSE_MIN
	warn = (c.bounce_rate > BOUNCE_WARN and c.hard >= BOUNCE_WARN_MIN) or c.complaints >= COMPLAINT_WARN_MIN
	return over_bounce, over_complaint, warn


def check_limits(now=None):
	"""Pause or warn by the unrounded rates; the rounded ones are only for people to read."""
	c = counts(now)
	s = frappe.get_single(SETTINGS)
	over_bounce, over_complaint, warning = decide(c)
	if over_bounce or over_complaint:
		if not cint(s.email_paused):
			pause(s, c, over_bounce, over_complaint)
		return "paused"
	if warning and not cint(s.email_paused):
		last = s.email_warned_at and get_datetime(s.email_warned_at)
		if not last or last < add_to_date(now_datetime(), days=-WARN_AGAIN_DAYS):
			warn(c)
		return "warning"
	return "paused" if cint(s.email_paused) else "ok"


def reason_lines(c, bounce, complaint):
	lines = []
	if bounce:
		lines.append(_("{0} of {1} emails ({2}) could not be delivered (they \"bounced\"). Our limit is 4%.").format(
			c.hard, c.tried, show_bounce(c.bounce_rate)))
	if complaint:
		lines.append(_("{0} people marked these emails as spam ({1}). Our limit is 0.1%.").format(
			c.complaints, show_complaint(c.complaint_rate)))
	return lines


def agency_sender_name():
	return frappe.conf.get("dezino360_agency_sender_name") or AGENCY_SENDER_NAME


def agency_alert_to():
	return frappe.conf.get("dezino360_agency_alert_email") or "grow@dezino360.com"


def pause(s, c, bounce, complaint):
	from dezino360.workspaces import is_agency_site

	lines = reason_lines(c, bounce, complaint)
	frappe.db.set_single_value(SETTINGS, {"email_paused": 1, "email_paused_at": now_datetime(),
		"email_pause_reason": " ".join(lines)})
	site = frappe.local.site
	summary = _("Instant reply and follow-ups PAUSED on {0}").format(site)
	body = "<p>" + "<br>".join(frappe.utils.escape_html(l) for l in lines) + "</p>" + _(
		"<p>Counted since {0} UTC: {1} emails tried, {2} hard bounces, {3} soft bounces, {4} complaints. "
		"Booking confirmations and reminders keep going. Resume by unticking \"Instant reply and follow-ups "
		"paused\" in Dezino360 Settings on {5}, after a look at what happened.</p>").format(
		c.since.strftime("%Y-%m-%d %H:%M"), c.tried, c.hard, c.soft, c.complaints, site)
	owner = (s.client_owner_email or "").strip()
	if not is_agency_site():
		body += "<p>" + (_("The client's owner ({0}) has been sent the pause email.").format(owner) if owner
			else _("No client owner's email is set in Dezino360 Settings, so the client hasn't been told.")) + "</p>"
	mail.send(recipients=[agency_alert_to()], subject=summary, message=body, add_unsubscribe_link=0, now=True)
	desk_note(summary, body)
	if owner and not is_agency_site():
		tell_client(owner, s, c, bounce, complaint)


def warn(c):
	frappe.db.set_single_value(SETTINGS, "email_warned_at", now_datetime())
	site = frappe.local.site
	summary = _("Email warning on {0}: bounces or complaints rising").format(site)
	body = _("<p>Over the last 30 days (since {0} UTC): {1} emails tried, {2} hard bounces ({3}), {4} complaints ({5}). "
		"Nothing is paused yet. The pause comes above 4% hard bounces (at least 5) or above 0.1% complaints (at least 2).</p>").format(
		c.since.strftime("%Y-%m-%d %H:%M"), c.tried, c.hard, show_bounce(c.bounce_rate), c.complaints, show_complaint(c.complaint_rate))
	mail.send(recipients=[agency_alert_to()], subject=summary, message=body, add_unsubscribe_link=0, now=True)
	desk_note(summary, body)


def desk_note(subject, body):
	"""A bell notification for every System Manager on this site (agency staff and the client's admins)."""
	from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification

	users = frappe.get_all("Has Role", filters={"role": "System Manager", "parenttype": "User",
		"parent": ["not in", ["Administrator", "Guest"]]}, pluck="parent", distinct=True)
	if users:
		enqueue_create_notification(sorted(set(users)), {"type": "Alert", "subject": subject, "email_content": body,
			"document_type": SETTINGS, "document_name": SETTINGS})


def tell_client(owner, s, c, bounce, complaint):
	"""The owner-approved email (10 Nov 2026, SES-PLAN.md section 8)."""
	first = frappe.db.get_value("User", owner, "first_name") or ""
	mail.send(
		recipients=[owner],
		subject=_("Your automatic emails to new leads are paused"),
		template="d360_email_paused",
		args={"first_name": first, "lines": reason_lines(c, bounce, complaint), "sender_name": agency_sender_name()},
		reply_to=agency_alert_to(),
		add_unsubscribe_link=0,
		now=True,
	)


def resumed(doc):
	"""Dezino360 Settings validate: a person unticked the pause; counting starts again now."""
	if doc.has_value_changed("email_paused") and not cint(doc.email_paused):
		doc.email_counted_from = now_datetime()
		doc.email_pause_reason = None
		doc.email_paused_at = None


def daily_check():
	"""Daily: the 30-day window moves on even without new events (a pause never lifts by itself)."""
	if frappe.conf.get("dezino360_ses_topic_arn"):
		check_limits()
