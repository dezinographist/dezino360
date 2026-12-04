"""The Agency Console (owner, 3 Dec 2026; part C), on app.dezino360.com, for agency admins only (role Dezino Agency).

Page: /console (www/console.html). It lists every workspace with its figures and lets an agency admin ask for an action.
An action that changes the server (create a demo or client workspace, point the demo phone, clear sample leads, pause,
resume, export, delete) is checked here, written to the log "Dezino Console Action" (who, when, what) as Queued, and run
by the server's console runner (infra/frappe/hub-console-runner, every minute), which uses the same scripts as by hand
(hub-new-demo, hub-new-client, hub-demo-phone ...) and writes the result back. The web app itself never gets access to
the server's containers.

Figures per workspace are collected by the runner every 10 minutes (site_stats on each workspace, save_stats here).
Deleting a workspace: only after an automatic export, with the workspace's name typed to confirm, and logged (gate 5).
There is no "log in as the client" (owner, 3 Dec 2026).
"""

import json
import re
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime, validate_email_address

from dezino360 import languages
from dezino360.workspaces import has_app_permission, is_agency_site

ACTION = "Dezino Console Action"
WORKSPACE = "Dezino Workspace"
DOMAIN = "dezino360.com"
RESERVED = {"www", "app", "mail", "send", "in", "au", "us", "api", "admin", "hub", "status", "demo", "lists", "console"}
SLUG = re.compile(r"^[a-z0-9]([a-z0-9-]{0,28}[a-z0-9])?$")
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
DEMO_PHONE = "+14844818434"
AGENCY_STATS = "dezino360:console:agency"
# Phone numbers (owner, 4 Dec 2026): a client's own US number, from Telnyx, Twilio or Plivo, sent by SIP to our LiveKit
# address and on to Daisy for one workspace (infra/voice/livekit-numbers.py; the runner does the change).
PHONE_STATE = "dezino360:console:phones"
PROVIDERS = ("Telnyx", "Twilio", "Plivo")
SIP_URI = "sip:3zttafimc07.sip.livekit.cloud;transport=tcp"
PROTECTED = {"+17437777976": "the agency line: it moves to Daisy only on the switch date",
	DEMO_PHONE: "the demo line: use Demo phone above"}
US_NUMBER = re.compile(r"^\+1[2-9]\d{2}[2-9]\d{6}$")


def _require_agency():
	if not has_app_permission():
		frappe.throw(_("The Agency Console is for agency admins only."), frappe.PermissionError)


def _clean(value, length=80):
	return re.sub(r"\s+", " ", str(value or "")).strip()[:length]


def _known(slug):
	return frappe.db.exists(WORKSPACE, slug)


def _check_new_slug(slug):
	if not SLUG.match(slug or "") or slug in RESERVED:
		frappe.throw(_("The name must be 2-30 lower-case letters, numbers or dashes, and not a reserved name."))
	if _known(slug):
		frappe.throw(_("{0}.{1} already exists.").format(slug, DOMAIN))


def _person(p, need_email=True):
	first, last, email = _clean(p.get("first_name"), 40), _clean(p.get("last_name"), 40), _clean(p.get("email"), 120).lower()
	if not first:
		frappe.throw(_("The contact's first name is required."))
	if need_email and not validate_email_address(email):
		frappe.throw(_("The contact's email isn't valid."))
	return first, last, email


def _hhmm(v, label):
	v = _clean(v, 5)
	if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
		frappe.throw(_("{0} must be a time like 09:00.").format(label))
	return v


def _number(v):
	"""+1 and 10 digits, from what was typed ("(484) 555-0100", "1 484 555 0100"...)."""
	digits = re.sub(r"\D", "", str(v or ""))
	if len(digits) == 10:
		digits = "1" + digits
	number = "+" + digits
	if not US_NUMBER.match(number):
		frappe.throw(_("Give a US number, e.g. +1 484 555 0100."))
	if number in PROTECTED:
		frappe.throw(_("{0} is {1}.").format(number, PROTECTED[number]))
	return number


def _validate(action, p):
	"""The cleaned parameters for an action, or an error. The runner checks again before it runs anything."""
	if action == "unlink_number":
		number = _number(p.get("number"))
		on = next((r for r in (frappe.cache.get_value(PHONE_STATE) or {}).get("rows", []) if r.get("number") == number), None)
		site = (on or {}).get("site") or ""
		slug = site.split(".")[0] if site.endswith("." + DOMAIN) else ""
		if not slug or not _known(slug):
			slug = "phone-numbers"  # not on a workspace (any more): the lock is on the numbers themselves
		return slug, {"workspace": slug, "number": number, "site": site}
	if action == "create_demo":
		slug = _clean(p.get("slug"), 30).lower()
		_check_new_slug(slug)
		first, last, email = _person(p)
		logo = _clean(p.get("logo_url"), 300)
		if logo and not re.fullmatch(r"https://[^\s\"'<>]+", logo):
			frappe.throw(_("The logo must be an https:// address."))
		option = p.get("language_option") or "English only"
		if option not in languages.OFFERED:
			frappe.throw(_("Unknown language option."))
		tz = _clean(p.get("time_zone"), 60) or "America/Chicago"
		try:
			ZoneInfo(tz)
		except Exception:
			frappe.throw(_("{0} isn't a known time zone.").format(tz))
		days = [d for d in DAYS if d in (p.get("booking_days") or [])]
		if not days:
			frappe.throw(_("Pick at least one booking day."))
		start, end = _hhmm(p.get("booking_start") or "09:00", _("Start")), _hhmm(p.get("booking_end") or "17:00", _("End"))
		if start >= end:
			frappe.throw(_("The booking hours must end after they start."))
		business, industry = _clean(p.get("business"), 80), _clean(p.get("industry"), 120)
		if not business or not industry:
			frappe.throw(_("Business name and industry are required."))
		return slug, {"slug": slug, "business": business, "industry": industry, "first_name": first, "last_name": last,
			"email": email, "logo_url": logo, "language_option": option, "real_email": bool(cint(p.get("real_email"))),
			"time_zone": tz, "booking_days": ",".join(days), "booking_start": start, "booking_end": end}
	if action == "create_client":
		slug = _clean(p.get("slug"), 30).lower()
		_check_new_slug(slug)
		first, last, email = _person(p)
		client = _clean(p.get("client_name"), 80)
		if not client:
			frappe.throw(_("The client's name is required."))
		return slug, {"slug": slug, "client_name": client, "first_name": first, "last_name": last, "email": email}
	slug = _clean(p.get("workspace"), 30).lower()
	ws = frappe.db.get_value(WORKSPACE, slug, ["name", "kind", "status", "site"], as_dict=True)
	if not ws:
		frappe.throw(_("No such workspace."))
	if action == "link_number":
		provider = p.get("provider")
		if provider not in PROVIDERS:
			frappe.throw(_("Choose the provider: {0}.").format(", ".join(PROVIDERS)))
		if ws.status == "Paused":
			frappe.throw(_("{0} is paused. Resume it first.").format(slug))
		return slug, {"workspace": slug, "site": ws.site, "provider": provider, "number": _number(p.get("number"))}
	if action in ("demo_phone", "clear_samples") and ws.kind != "Demo":
		frappe.throw(_("Only a demo workspace can do that."))
	if action == "pause" and ws.status == "Paused":
		frappe.throw(_("It's already paused."))
	if action == "resume" and ws.status != "Paused":
		frappe.throw(_("It isn't paused."))
	if action == "delete":
		if _clean(p.get("confirm"), 30) != slug:
			frappe.throw(_("Type the workspace's name exactly ({0}) to confirm the delete.").format(slug))
		if ws.site == f"demo.{DOMAIN}":
			frappe.throw(_("demo.dezino360.com is the test workspace and isn't deleted from here."))
	return slug, {"workspace": slug, "site": ws.site, **({"confirm": slug} if action == "delete" else {})}


SUMMARY = {
	"create_demo": "Create demo {slug}.dezino360.com ({business})", "create_client": "Create client workspace {slug}.dezino360.com ({client_name})",
	"demo_phone": "Point the demo phone +1 484 481 8434 at {workspace}", "clear_samples": "Clear sample and TEST leads in {workspace}",
	"pause": "Pause {workspace}", "resume": "Resume {workspace}", "export": "Export {workspace}",
	"delete": "Delete {workspace} (after an automatic export)",
	"link_number": "Link {number} ({provider}) to {workspace}", "unlink_number": "Unlink {number}",
}


@frappe.whitelist(methods=["POST"])
def request(action, params=None):
	"""Queue a Console action (agency admins only). Returns the log entry's name."""
	_require_agency()
	if action not in SUMMARY:
		frappe.throw(_("Unknown action."))
	p = json.loads(params) if isinstance(params, str) else (params or {})
	slug, clean = _validate(action, p)
	if frappe.db.exists(ACTION, {"workspace": slug, "status": ["in", ["Queued", "Running"]]}):
		frappe.throw(_("Something is already running for {0}. Wait for it to finish.").format(slug))
	doc = frappe.get_doc({"doctype": ACTION, "action": action, "workspace": slug, "status": "Queued",
		"summary": SUMMARY[action].format(**clean), "requested_by": frappe.session.user, "requested_at": now_datetime(),
		"params": json.dumps(clean, indent=1)}).insert(ignore_permissions=True)
	frappe.db.commit()
	return {"action": doc.name, "summary": doc.summary}


@frappe.whitelist(methods=["GET"])
def state():
	"""The page's data: workspaces with their figures, the latest actions, and where the demo phone points."""
	_require_agency()
	rows = frappe.get_all(WORKSPACE, fields=["workspace", "client_name", "site", "status", "kind", "created_on", "plan",
		"language_option", "receptionist_on", "minutes_used", "minutes_plan", "email_mode", "phone_number", "ai_on", "ai_spend",
		"last_activity", "leads", "stats_at"], order_by="kind asc, client_name asc")
	actions = frappe.get_all(ACTION, fields=["name", "action", "workspace", "status", "summary", "requested_by", "requested_at",
		"finished_at", "result"], order_by="creation desc", limit=25)
	for a in actions:
		a.result = (a.result or "")[-600:]
	agency = frappe.cache.get_value(AGENCY_STATS) or {}
	phone = next((r.workspace for r in rows if r.phone_number == DEMO_PHONE), None)
	phones = frappe.cache.get_value(PHONE_STATE) or {}
	return {"workspaces": rows, "actions": actions, "agency": agency, "demo_phone_on": phone, "offered": list(languages.OFFERED),
		"phones": phones.get("rows", []), "phones_at": phones.get("at"), "phones_error": phones.get("error"),
		"providers": list(PROVIDERS), "sip_uri": SIP_URI, "groundwire": _groundwire()}


def _groundwire():
	"""The agency line's Groundwire status, as the Worker last reported it (0.1.38)."""
	from dezino360.voicemail import LINE_STATUS

	return frappe.cache.get_value(LINE_STATUS) or {}


# ---- for the server's console runner (bench execute; runs as Administrator) ------------------------------------------


def next_job():
	"""The oldest queued action, now Running; None when there is nothing to do."""
	if not is_agency_site():
		return None
	name = frappe.db.get_value(ACTION, {"status": "Queued"}, "name", order_by="creation asc")
	if not name:
		return None
	frappe.db.set_value(ACTION, name, {"status": "Running", "started_at": now_datetime()}, update_modified=False)
	frappe.db.commit()
	d = frappe.get_doc(ACTION, name)
	return {"name": d.name, "action": d.action, "workspace": d.workspace, "params": json.loads(d.params or "{}")}


def finish_job(name, status, result="", workspace=None):
	"""The runner's result. workspace: fields to set on the registry row (JSON), e.g. {"kind": "Demo"}."""
	if status not in ("Done", "Failed", "Refused"):
		status = "Failed"
	frappe.db.set_value(ACTION, name, {"status": status, "finished_at": now_datetime(), "result": str(result)[-20000:]},
		update_modified=False)
	upd = json.loads(workspace) if isinstance(workspace, str) else (workspace or {})
	slug = frappe.db.get_value(ACTION, name, "workspace")
	allowed = {"kind", "created_on", "plan", "status", "paused_switches", "client_name"}
	if upd.get("_delete") and slug and frappe.db.exists(WORKSPACE, slug):
		frappe.delete_doc(WORKSPACE, slug, ignore_permissions=True, force=True)
	elif slug and frappe.db.exists(WORKSPACE, slug):
		vals = {k: v for k, v in upd.items() if k in allowed}
		if vals:
			frappe.db.set_value(WORKSPACE, slug, vals, update_modified=False)
		if vals.get("status") in ("Paused", "Active"):
			_logins(slug, vals["status"] == "Active")
	frappe.db.commit()
	return "ok"


def _logins(slug, open_):
	"""Paused: only the agency can still log in to the workspace (its login client's roles); resumed: its users again."""
	from dezino360.install import AGENCY_ROLE

	ws = frappe.db.get_value(WORKSPACE, slug, ["oauth_client", "role"], as_dict=True)
	if not ws or not ws.oauth_client:
		return
	client = frappe.get_doc("OAuth Client", ws.oauth_client)
	client.set("allowed_roles", ([{"role": ws.role}] if open_ else []) + [{"role": AGENCY_ROLE}])
	client.save(ignore_permissions=True)


def save_phone_state(data):
	"""On the agency site: the runner's list of phone numbers (LiveKit trunks + the receptionist's routing file)."""
	if not is_agency_site():
		return "agency site only"
	d = json.loads(data) if isinstance(data, str) else (data or {})
	frappe.cache.set_value(PHONE_STATE, {**d, "at": str(now_datetime())}, expires_in_sec=3 * 3600)
	return "ok"


def _ai_spend():
	"""This month's AI spend, counted from the AI Use log (0.1.37)."""
	try:
		from dezino360.ai import month_spend

		return month_spend()
	except Exception:
		return 0.0


def site_stats():
	"""Run on each workspace: its figures for the Console (read only)."""
	s = frappe.get_single("Dezino360 Settings")
	conf = frappe.conf
	server = (conf.get("mail_server") or "").lower()
	catcher = (conf.get("dezino360_mail_catcher") or "mailpit").lower()
	if not server or server == catcher or "mailpit" in server:
		server = ""  # only the test mail catcher: no real email
	mode = "catcher (no real email)" if not server else ("SES" if "amazonaws" in server else "Brevo" if "brevo" in server else "SMTP")
	if conf.get("dezino360_demo") and server:
		mode += " (allow-list only)"
	if cint(s.get("email_paused")):
		mode = f"PAUSED ({mode})"
	last = None
	for dt in ("CRM Lead", "Dezino360 Call", "Communication", "CRM Deal"):
		try:
			v = frappe.db.get_value(dt, {}, "max(modified)")
			if v and (not last or v > last):
				last = v
		except Exception:
			pass
	return {
		"site": frappe.local.site, "demo": bool(cint(conf.get("dezino360_demo"))), "created_on": conf.get("dezino360_demo_created"),
		"plan": conf.get("dezino360_plan") or "", "language_option": (s.get("voice_languages") or "English only"),
		"receptionist_on": cint(s.get("voice_enabled")), "minutes_used": flt(s.get("voice_minutes_used")),
		"minutes_plan": flt(s.get("voice_plan_minutes")), "email_mode": mode,
		"ai_on": cint(s.get("ai_enabled")), "ai_spend": _ai_spend(),
		"last_activity": str(last) if last else None, "leads": frappe.db.count("CRM Lead"),
	}


def save_stats(rows):
	"""On the agency site: the runner's collected figures. rows: JSON list of site_stats() plus "phone_number"."""
	if not is_agency_site():
		return "agency site only"
	rows = json.loads(rows) if isinstance(rows, str) else rows
	now = now_datetime()
	for r in rows:
		site = r.get("site") or ""
		if site == frappe.local.site:
			frappe.cache.set_value(AGENCY_STATS, {**r, "stats_at": str(now)}, expires_in_sec=3600)
			continue
		slug = site.split(".")[0]
		if not frappe.db.exists(WORKSPACE, slug):
			continue
		vals = {k: r.get(k) for k in ("language_option", "receptionist_on", "minutes_used", "minutes_plan", "email_mode",
			"ai_on", "ai_spend", "last_activity", "leads", "plan")}
		vals["phone_number"] = r.get("phone_number") or ""
		vals["stats_at"] = now
		current = frappe.db.get_value(WORKSPACE, slug, ["kind", "created_on"], as_dict=True)
		if not current.kind:
			vals["kind"] = "Demo" if r.get("demo") else "Client"
		if not current.created_on and r.get("created_on"):
			vals["created_on"] = r.get("created_on")
		frappe.db.set_value(WORKSPACE, slug, vals, update_modified=False)
	frappe.db.commit()
	return "ok"


# ---- what the runner runs on a workspace (bench execute on that site) -------------------------------------------------


def apply_demo_settings(language_option, time_zone, booking_days, booking_start, booking_end):
	"""After hub-new-demo: the Console form's language option, time zone and booking days and hours."""
	if language_option not in languages.OFFERED:
		frappe.throw("unknown language option")
	ZoneInfo(time_zone)
	frappe.db.set_single_value("Dezino360 Settings", {"voice_languages": language_option, "booking_time_zone": time_zone,
		"booking_days": booking_days, "booking_start": booking_start + ":00", "booking_end": booking_end + ":00"})
	frappe.db.commit()
	return "ok"


def pause_switches(pause):
	"""Pause: the receptionist off and the lead emails paused, remembering the switches; resume puts them back."""
	s = frappe.get_single("Dezino360 Settings")
	if cint(pause):
		before = {"voice_enabled": cint(s.voice_enabled), "email_paused": cint(s.email_paused)}
		frappe.db.set_single_value("Dezino360 Settings", {"voice_enabled": 0, "email_paused": 1,
			"email_pause_reason": "Paused by the agency (Agency Console)"})
		frappe.db.commit()
		return json.dumps(before)
	return "ok"


def resume_switches(before):
	b = json.loads(before) if before else {"voice_enabled": 0, "email_paused": 0}
	frappe.db.set_single_value("Dezino360 Settings", {"voice_enabled": cint(b.get("voice_enabled")),
		"email_paused": cint(b.get("email_paused")), "email_pause_reason": "" if not cint(b.get("email_paused")) else None})
	frappe.db.commit()
	return "ok"


def clear_samples():
	"""A demo's sample and TEST leads (and their notes, deals and bookings) removed. Demo workspaces only."""
	if not cint(frappe.conf.get("dezino360_demo")):
		frappe.throw("demo workspaces only")
	n = {"leads": 0, "deals": 0, "bookings": 0}
	leads = frappe.get_all("CRM Lead", or_filters=[["first_name", "like", "%(Sample)%"], ["last_name", "like", "%(Sample)%"],
		["first_name", "like", "TEST%"], ["email", "like", "%@example.com"]], pluck="name")
	for b in frappe.get_all("Dezino360 Booking", filters={"lead": ["in", leads or [""]]}, pluck="name"):
		frappe.delete_doc("Dezino360 Booking", b, ignore_permissions=True, force=True); n["bookings"] += 1
	for d in frappe.get_all("CRM Deal", filters={"lead": ["in", leads or [""]]}, pluck="name"):
		frappe.delete_doc("CRM Deal", d, ignore_permissions=True, force=True); n["deals"] += 1
	for name in leads:
		for dt, f in {"FCRM Note": "reference_docname", "Comment": "reference_name", "ToDo": "reference_name",
				"Communication": "reference_name", "Email Queue": "reference_name"}.items():
			for x in frappe.get_all(dt, filters={f: name}, pluck="name"):
				frappe.delete_doc(dt, x, ignore_permissions=True, force=True)
		frappe.delete_doc("CRM Lead", name, ignore_permissions=True, force=True); n["leads"] += 1
	frappe.db.commit()
	return json.dumps(n)
