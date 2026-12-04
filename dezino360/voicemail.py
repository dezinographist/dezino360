"""Voicemail: the phone line's last step, and Daisy's heartbeat (owner, 3 Dec 2026: APPROVED; live with the post-demo
release, BEFORE the phone switch). docs/phone-fallback-2026-12.md.

When neither the AI receptionist (Daisy) nor Retell can take a call, the website's Worker plays the approved greeting
(recorded once in Daisy's English voice, Bree) and Telnyx records a message. The Worker then sends it here, signed with the
lead intake's secret (the Worker's HUB_INTAKE_SECRET), within the 10 minutes Telnyx keeps the recording's link:
  voicemail  kind "recording": the caller's number, length, the recording (mp3). The caller's lead (found by phone
             number, or a new one: source Phone) gets a note and the recording attached as a private file. No new-lead
             alert from here: the Worker emails the owner (grow@dezino360.com) itself.
             kind "transcript": Telnyx's transcript, added to the same lead's note.
  purge      daily: voicemail recordings older than 90 days are deleted (guardrail 7: recordings kept 90 days).
Daisy's heartbeat: the receptionist posts "heartbeat" every minute (signed with its own secret); "ready" tells the Worker
whether a heartbeat came in the last READY_SECONDS, so calls go straight to voicemail when Daisy is down.
"""

import base64
import time
from datetime import timedelta

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, now_datetime

from dezino360.intake import Refused, add_note, clean, find_duplicate, phone_key, verify

HEARTBEAT = "dezino360:voice_heartbeat"
READY_SECONDS = 150  # 2 missed heartbeats and a half
CALL_LEAD = "dezino360:voicemail:lead:"  # call id -> lead, for the transcript that follows
PREFIX = "voicemail-"  # recordings' file names; the purge deletes only these
KEEP_DAYS = 90
MAX_AUDIO = 6 * 1024 * 1024  # bytes; a 2-minute mp3 is well under 1 MB


def _answer(handler, secret, what):
	raw = frappe.request.get_data() or b""
	h = frappe.request.headers
	try:
		data = verify(raw, h.get("X-D360-Timestamp", ""), h.get("X-D360-Signature", ""), secret, what)
		frappe.set_user("Administrator")  # the signature proved the sender
		return {"ok": True, **handler(data)}
	except Refused as e:
		frappe.local.response["http_status_code"] = e.status
		return {"ok": False, "error": e.reason}


# ---- Daisy's heartbeat -----------------------------------------------------------------------------------------------


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=240, seconds=60 * 60)
def heartbeat():
	"""From the receptionist, every minute (signed with this workspace's receptionist secret)."""

	def run(data):
		frappe.cache.set_value(HEARTBEAT, int(time.time()), expires_in_sec=24 * 3600)
		return {}

	return _answer(run, "dezino360_voice_secret", "receptionist")


@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=600, seconds=60 * 60)
def ready():
	"""For the Worker, before it rings Daisy: {"ready": true} if her heartbeat came in the last READY_SECONDS. Nothing else."""
	last = cint(frappe.cache.get_value(HEARTBEAT))
	return {"ready": bool(last and time.time() - last <= READY_SECONDS)}


# ---- Groundwire on the agency line (0.1.38, owner 4 Dec 2026) ------------------------------------------------------------

LINE_STATUS = "dezino360:groundwire_status"


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=120, seconds=60 * 60)
def line_status():
	"""From the website's Worker, every 15 minutes in ring hours: whether Groundwire (the owner's phone app, rung first on
	the agency line) is registered with Telnyx. Signed with the lead intake's secret. Shown in the Agency Console.
	{"groundwire": {"registered": true|false|null, "checked_at", "offline_since", "error", "emails_today"}}"""

	def run(data):
		g = data.get("groundwire") if isinstance(data.get("groundwire"), dict) else {}
		frappe.cache.set_value(LINE_STATUS, {
			"registered": g.get("registered") if isinstance(g.get("registered"), bool) else None,
			"checked_at": clean(g.get("checked_at"), 40), "offline_since": clean(g.get("offline_since"), 40),
			"error": clean(g.get("error"), 200), "emails_today": cint(g.get("emails_today")),
		}, expires_in_sec=3 * 24 * 3600)
		return {}

	return _answer(run, "dezino360_intake_secret", "line")


# ---- voicemail -------------------------------------------------------------------------------------------------------


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=60, seconds=60 * 60)
def voicemail():
	"""{"kind": "recording", "call_id", "from", "seconds", "audio": base64 mp3, "at": ISO time} or
	{"kind": "transcript", "call_id", "text"}; signed with the lead intake's secret (from the Worker)."""
	return _answer(_voicemail, "dezino360_intake_secret", "voicemail")


def _voicemail(data):
	call_id = clean(data.get("call_id"), 140)
	if not call_id:
		raise Refused("call_id is required", 400)
	if data.get("kind") == "transcript":
		lead = frappe.cache.get_value(CALL_LEAD + call_id)
		text = str(data.get("text") or "").strip()[:4000]
		if not lead or not frappe.db.exists("CRM Lead", lead):
			raise Refused("no voicemail lead for this call (yet)", 404)
		if text:
			add_note(lead, "Voicemail transcript", frappe.utils.escape_html(text).replace("\n", "<br>"))
			frappe.db.commit()
		return {"lead": lead}
	if data.get("kind") != "recording":
		raise Refused("kind must be recording or transcript", 400)
	done = frappe.cache.get_value(CALL_LEAD + call_id)
	if done:
		return {"lead": done, "result": "already recorded"}
	number = clean(data.get("from"), 40)
	phone = number if phone_key(number) else ""
	seconds = max(cint(data.get("seconds")), 0)
	try:
		audio = base64.b64decode(data.get("audio") or "", validate=True)
	except Exception:
		raise Refused("audio is not base64", 400)
	if len(audio) > MAX_AUDIO:
		raise Refused("audio too large", 413)
	lead = find_duplicate("", phone) if phone else None
	if not lead:
		from dezino360.crm_setup import owner_email

		owner = owner_email()
		doc = frappe.get_doc({"doctype": "CRM Lead", "first_name": "Caller", "last_name": phone or "(number withheld)",
			"mobile_no": phone, "source": "Phone",
			"lead_owner": owner if frappe.db.exists("User", owner) else None})
		doc.flags.d360_voicemail = True  # alerts.new_lead_alert skips it: the Worker emails the owner itself
		lead = doc.insert(ignore_permissions=True).name
	when = clean(data.get("at"), 40) or now_datetime().strftime("%Y-%m-%d %H:%M")
	stamp = now_datetime().strftime("%Y%m%d-%H%M%S")
	if audio:
		frappe.get_doc({"doctype": "File", "file_name": f"{PREFIX}{stamp}-{frappe.generate_hash(length=6)}.mp3",
			"is_private": 1, "attached_to_doctype": "CRM Lead", "attached_to_name": lead, "content": audio}).insert(ignore_permissions=True)
	add_note(lead, "Voicemail", frappe.utils.escape_html(
		f"Voicemail from {number or 'a withheld number'}, {when} ({seconds} s). The line's AI receptionist couldn't take the call. "
		f"{'The recording is attached (kept 90 days).' if audio else 'No recording came with it.'} The transcript follows when ready."))
	frappe.cache.set_value(CALL_LEAD + call_id, lead, expires_in_sec=2 * 24 * 3600)
	frappe.db.commit()
	return {"lead": lead, "lead_url": frappe.utils.get_url(f"/crm/leads/{lead}")}


def purge(now=None):
	"""Daily: delete voicemail recordings older than 90 days. `now` lets the tests pretend time has passed."""
	cutoff = (now or now_datetime()) - timedelta(days=KEEP_DAYS)
	names = frappe.get_all("File", filters={"file_name": ["like", f"{PREFIX}%"], "attached_to_doctype": "CRM Lead",
		"creation": ["<", cutoff]}, pluck="name")
	for name in names:
		frappe.delete_doc("File", name, ignore_permissions=True, force=True)
	frappe.db.commit()
	return len(names)
