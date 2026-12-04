"""Basic AI in the CRM (owner, 3 Dec 2026; part E). Model claude-haiku-5-5, effort medium. Light, and it never sends
anything by itself: every output is a draft a person reads, edits and uses (or not), labelled "AI draft".

  - Lead summary (button on a lead): three short lines and a suggested next step; also kept as a note "AI draft: summary".
  - Draft a reply (button on a lead): an email draft in the lead's own language (languages.py); the user copies it into the
    CRM's email box, edits it and sends it. Nothing is sent from here.
  - Lead priority on arrival: Hot / Warm / Cold with a one-line reason, on new leads (a background job), editable.
  - Contract pre-fill from a deal (contracts.py) uses draft().

Fair use, per workspace (Dezino360 Settings -> AI): on/off switch; monthly spend cap (default US$5); alert at 80% to the
agency (grow@dezino360.com); at 100% the AI stops until next month. Every request is logged ("Dezino360 AI Use": feature,
tokens, cost; never the text). Inputs are cut to MAX_INPUT_CHARS (well under 100,000 tokens, where Haiku's price rises 5x).
The key is the Hub's own (site config dezino360_anthropic_key, set with infra/hub-keys.sh), never shown or logged.
The prompts allow only the CRM's own data: no invented facts, prices, promises or names.
"""

import json
import re

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from dezino360 import languages, mail

MODEL = "claude-haiku-5-5"
EFFORT = "medium"
# Haiku 5.5, Anthropic's prices (claude-api reference, read 3 Dec 2026): per 1M tokens, prompts up to 100K tokens.
PRICE_IN, PRICE_OUT = 0.10, 0.50
MAX_INPUT_CHARS = 24000  # about 6,000 tokens: far below the 100K-token price step
USE = "Dezino360 AI Use"
AGENCY_ALERT = "grow@dezino360.com"
LABEL = "AI draft"
RULES = (
	"Use ONLY the facts in the data given. Never invent names, prices, discounts, dates, timelines, guarantees, results or "
	"product details. If something isn't in the data, leave it out or say it isn't known. Be brief and plain."
)


class AIOff(Exception):
	pass


def _settings():
	return frappe.get_cached_doc("Dezino360 Settings")


def _month():
	return now_datetime().strftime("%Y-%m")


def status():
	"""(on, reason): may the AI run on this workspace now?"""
	s = _settings()
	if not cint(s.get("ai_enabled")):
		return False, _("AI is switched off for this workspace.")
	if not frappe.conf.get("dezino360_anthropic_key"):
		return False, _("AI isn't set up on the server yet.")
	cap = flt(s.get("ai_cap")) or 5.0
	if month_spend() >= cap:
		return False, _("This month's AI allowance is used up. It starts again next month.")
	return True, ""


def month_spend():
	"""This month's AI spend: the sum of this month's "Dezino360 AI Use" log (0.1.37, owner 4 Dec 2026). Counted from the
	log every time, never read-add-write, so two requests at the same moment can't lose one."""
	start = now_datetime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
	total = frappe.db.sql(f"select coalesce(sum(cost_usd), 0) from `tab{USE}` where `at` >= %s", (start,))
	return round(flt(total[0][0]) if total else 0.0, 6)


def _count(feature, usage, ok):
	"""Log tokens and cost (no text), add to the month's spend, alert at 80%, stop at 100%."""
	tin = cint(getattr(usage, "input_tokens", 0)) + cint(getattr(usage, "cache_read_input_tokens", 0) or 0) + cint(
		getattr(usage, "cache_creation_input_tokens", 0) or 0)
	tout = cint(getattr(usage, "output_tokens", 0))
	cost = round(tin * PRICE_IN / 1e6 + tout * PRICE_OUT / 1e6, 6)
	frappe.get_doc({"doctype": USE, "at": now_datetime(), "feature": feature, "model": MODEL, "input_tokens": tin,
		"output_tokens": tout, "cost_usd": cost, "ok": 1 if ok else 0}).insert(ignore_permissions=True)
	s = frappe.get_single("Dezino360 Settings")
	month = _month()
	spend = month_spend()  # the log, this request included (the settings field only shows it)
	vals = {"ai_month": month, "ai_spend_month": spend}
	if s.ai_month != month:
		vals["ai_alert_80"] = 0
	cap = flt(s.ai_cap) or 5.0
	if spend >= 0.8 * cap and not (cint(s.ai_alert_80) and s.ai_month == month):
		vals["ai_alert_80"] = 1
		try:
			mail.send(recipients=[AGENCY_ALERT], subject=f"AI fair use: {round(100 * spend / cap)}% of this month's AI "
				f"allowance used on {frappe.local.site}", message=f"<p>{frappe.local.site} has used US${spend:.2f} of its US${cap:.2f} "
				"AI allowance this month. At 100% the AI features stop until next month (Dezino360 Settings -> AI).</p>")
		except Exception:
			frappe.log_error(title="Dezino360 AI: 80% alert not sent")
	frappe.db.set_single_value("Dezino360 Settings", vals)
	frappe.db.commit()


def _client():
	import anthropic

	return anthropic.Anthropic(api_key=frappe.conf.get("dezino360_anthropic_key"), timeout=45.0, max_retries=1)


def draft(feature, system, data, schema, max_tokens=1200):
	"""One request: the system prompt, the CRM data (cut to MAX_INPUT_CHARS), and a JSON schema for the answer."""
	on, why = status()
	if not on:
		raise AIOff(why)
	text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, default=str)
	text = text[:MAX_INPUT_CHARS]
	import anthropic

	try:
		r = _client().messages.create(
			model=MODEL, max_tokens=max_tokens, system=f"{system}\n\n{RULES}",
			output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": schema}},
			messages=[{"role": "user", "content": f"<crm_data>\n{text}\n</crm_data>"}],
		)
	except anthropic.APIStatusError as e:
		frappe.log_error(title=f"Dezino360 AI: {feature} refused by the API ({e.status_code})")  # no text logged
		raise AIOff(_("The AI isn't available right now. Try again in a minute."))
	except anthropic.APIConnectionError:
		frappe.log_error(title=f"Dezino360 AI: {feature} could not reach the API")
		raise AIOff(_("The AI isn't available right now. Try again in a minute."))
	ok = r.stop_reason not in ("refusal", "max_tokens")
	_count(feature, r.usage, ok)
	if not ok:
		raise AIOff(_("The AI couldn't draft this one."))
	out = next((b.text for b in r.content if b.type == "text"), "")
	return json.loads(out)


# ---- what the AI sees about a lead (the CRM's own data only) ------------------------------------------------------------


def _lead_data(name):
	lead = frappe.get_doc("CRM Lead", name)
	fields = ("first_name", "last_name", "organization", "source", "status", "city_state", "market", "plan_of_interest",
		"d360_language", "creation")
	data = {k: lead.get(k) for k in fields if lead.get(k)}
	data["notes"] = [{"title": n.title, "text": frappe.utils.strip_html(n.content or "")[:2000], "at": str(n.creation)}
		for n in frappe.get_all("FCRM Note", filters={"reference_doctype": "CRM Lead", "reference_docname": name},
			fields=["title", "content", "creation"], order_by="creation desc", limit=8)]
	data["emails"] = [{"direction": c.sent_or_received, "subject": c.subject, "text": frappe.utils.strip_html(c.content or "")[:1500],
		"at": str(c.creation)} for c in frappe.get_all("Communication", filters={"reference_doctype": "CRM Lead",
			"reference_name": name, "communication_medium": "Email"}, fields=["sent_or_received", "subject", "content", "creation"],
			order_by="creation desc", limit=5)]
	data["business"] = _settings().business_name
	return lead, data


def _check_lead(name):
	if not frappe.has_permission("CRM Lead", "read", name):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
def lead_summary(lead):
	"""Three lines and a next step, for a person to read. Also kept as a note labelled AI draft."""
	_check_lead(lead)
	_l, data = _lead_data(lead)
	try:
		out = draft("summary", "You help a small business's sales team. Summarise this lead in exactly three short lines "
			"(who, what they need, where things stand) and suggest one next step.", data,
			{"type": "object", "properties": {"lines": {"type": "array", "items": {"type": "string"}},
				"next_step": {"type": "string"}}, "required": ["lines", "next_step"], "additionalProperties": False}, 600)
	except AIOff as e:
		frappe.throw(str(e))
	lines = [l.strip() for l in out.get("lines", [])][:3]
	text = "\n".join(lines) + f"\n\nSuggested next step: {out.get('next_step', '').strip()}"
	frappe.get_doc({"doctype": "FCRM Note", "title": f"{LABEL}: summary", "content": frappe.utils.escape_html(text).replace(
		"\n", "<br>"), "reference_doctype": "CRM Lead", "reference_docname": lead}).insert(ignore_permissions=True)
	return {"label": LABEL, "text": text}


@frappe.whitelist(methods=["POST"])
def draft_reply(lead):
	"""An email draft in the lead's language. Nothing is sent: the user copies, edits and sends it from the CRM."""
	_check_lead(lead)
	l, data = _lead_data(lead)
	code = languages.email_language(_settings(), l.get("d360_language"))
	lang = {"hi": "Hindi (polite आप; English words people use in Hindi are fine)", "es": "Spanish (formal usted)"}.get(code, "English")
	try:
		out = draft("reply", f"Write a short, friendly reply email from {data.get('business') or 'the business'} to this lead, in "
			f"{lang}. Answer what they asked using only the data; if a price or detail isn't in the data, offer a short call or a "
			"quotation instead of guessing. No sign-off name.", data,
			{"type": "object", "properties": {"subject": {"type": "string"}, "body": {"type": "string"}},
				"required": ["subject", "body"], "additionalProperties": False}, 900)
	except AIOff as e:
		frappe.throw(str(e))
	return {"label": LABEL, "language": languages.NAMES.get(code, "English"), "subject": out.get("subject", "").strip(),
		"body": out.get("body", "").strip()}


# ---- priority on arrival ------------------------------------------------------------------------------------------------


def priority_on_insert(doc, method=None):
	"""CRM Lead after_insert: a background job sets Priority and its reason (editable). Junk and voicemail leads aside."""
	if doc.flags.get("d360_junk_call") or doc.status == "Junk Lead":
		return
	try:  # never in the way of a new lead: any problem here only means no AI priority
		if not status()[0]:
			return
		frappe.enqueue("dezino360.ai.set_priority", lead=doc.name, queue="short", enqueue_after_commit=True)
	except Exception:
		frappe.log_error(title="Dezino360 AI: priority job not queued")


def set_priority(lead):
	if not frappe.db.exists("CRM Lead", lead):
		return
	_l, data = _lead_data(lead)
	try:
		out = draft("priority", "Rate how promising this new lead is for the business: Hot (clear, ready need), Warm (real "
			"interest, details missing) or Cold (vague, unrelated or spam). Give one short reason from the data.", data,
			{"type": "object", "properties": {"priority": {"type": "string", "enum": ["Hot", "Warm", "Cold"]},
				"reason": {"type": "string"}}, "required": ["priority", "reason"], "additionalProperties": False}, 300)
	except AIOff:
		return
	except Exception:
		frappe.log_error(title="Dezino360 AI: priority not set")  # no lead text in the log
		return
	if out.get("priority") in ("Hot", "Warm", "Cold"):
		reason = re.sub(r"\s+", " ", out.get("reason", ""))[:130]
		frappe.db.set_value("CRM Lead", lead, {"d360_priority": out["priority"], "d360_priority_reason": f"{LABEL}: {reason}"},
			update_modified=False)
		frappe.db.commit()


# ---- the CRM buttons (a CRM form script, put in place after every migrate) --------------------------------------------

FORM_SCRIPT_NAME = "Dezino360 AI (Lead)"
FORM_SCRIPT = r"""// Dezino360: AI drafts on the lead page (owner, 3 Dec 2026). Nothing is sent by the AI.
function setupForm({ doc, call, createDialog, toast }) {
  const say = (m, bad) => { try { bad ? toast.error(m) : toast.success(m); } catch (e) { console.log(m); } };
  const show = (title, message) => createDialog({ title, message, size: "xl",
    actions: [{ label: "Copy", onClick: () => navigator.clipboard && navigator.clipboard.writeText(message) },
              { label: "Close", variant: "solid", onClick: (close) => close && close() }] });
  const ask = async (method, done) => {
    try { done(await call(method, { lead: doc.name })); }
    catch (e) { say((e && (e.messages && e.messages[0] || e.message)) || "The AI isn't available right now.", true); }
  };
  return {
    actions: [
      { label: "AI summary", onClick: () => ask("dezino360.ai.lead_summary", (r) => show("AI draft: summary", r.text)) },
      { label: "AI draft reply", onClick: () => ask("dezino360.ai.draft_reply", (r) =>
          show("AI draft: reply (" + r.language + ") - edit it, then send it from the email box", "Subject: " + r.subject + "\n\n" + r.body)) },
      { label: "Contract", onClick: () => window.open("/contracts?dt=CRM%20Lead&dn=" + encodeURIComponent(doc.name), "_blank") },
    ],
  };
}
"""


def install_form_script():
	"""After every migrate: the lead page's AI buttons (on every workspace)."""
	if not frappe.db.exists("DocType", "CRM Form Script"):
		return
	vals = {"dt": "CRM Lead", "view": "Form", "enabled": 1, "script": FORM_SCRIPT}
	if frappe.db.exists("CRM Form Script", FORM_SCRIPT_NAME):
		doc = frappe.get_doc("CRM Form Script", FORM_SCRIPT_NAME)
		if doc.script != FORM_SCRIPT or not doc.enabled:
			doc.update(vals)
			doc.save(ignore_permissions=True)
	else:
		frappe.get_doc({"doctype": "CRM Form Script", **vals}).insert(ignore_permissions=True, set_name=FORM_SCRIPT_NAME)
