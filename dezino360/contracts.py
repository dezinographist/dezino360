"""Contracts with e-signature, built into the Hub (owner, 3 Dec 2026; part F).

Why built in (not DocuSeal or Documenso): it stays fully Dezino360-branded on every workspace, uses each workspace's own
email rules (demo allow-lists, the catcher, SES), needs no extra server, licence or paid plan, and keeps the records in
the workspace's own database next to the lead or deal.

Flow
  1. A workspace user opens /contracts from a lead or deal, picks a template (English or Hindi): the merge fields are filled
     from the lead or deal. Optional: an AI draft of the scope ([[scope]], ai.py; labelled "AI draft", edited by a person).
  2. Send: the text is fixed (SHA-256 recorded) and the signer gets an email with a private signing link (/sign?t=...).
     The email goes through the workspace's own email rules, so a demo only ever reaches its allow-list.
  3. The signer reads it on a page with the business's name and logo, ticks the consent to sign electronically, types
     their name, draws a signature, (optionally) enters a code emailed to them, and signs, or declines with a reason.
  4. A workspace user countersigns. The final PDF has the contract, both signatures and a certificate page (audit trail
     with times, IP addresses, browsers and emails, and the document's SHA-256). Both sides get a copy by email.
  Status: Draft, Sent, Viewed, Signed, Declined, Expired (a daily job expires unsigned links past their date).

Legal note (for the owner): typed name + drawn signature with consent and an audit trail is the usual way to meet the US
ESIGN Act and UETA. India's IT Act may need Aadhaar eSign or a digital signature certificate for some documents: ask a
lawyer; that is not built.
"""

import base64
import hashlib
import html
import re
import secrets

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_days, cint, format_datetime, get_url, getdate, now_datetime, nowdate

from dezino360 import mail

DT, TEMPLATE = "Dezino Contract", "Dezino Contract Template"
LINK_DAYS = 30
CODE_MINUTES = 15
MAX_SIGNATURE = 300_000  # bytes of the PNG data URL
WORKSPACE_ROLES = {"System Manager", "Dezino Agency", "Sales Manager", "Sales User", "Dezino Workspace Member"}
MERGE = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")
CONSENT_EN = ("I agree to sign this document electronically. My typed name and drawn signature are my signature, with the "
	"same effect as signing on paper, and I agree to receive this document and its copy by email.")
CONSENT_HI = ("मैं इस दस्तावेज़ पर इलेक्ट्रॉनिक रूप से हस्ताक्षर करने के लिए सहमत हूँ। मेरा टाइप किया हुआ नाम और बनाया हुआ "
	"हस्ताक्षर मेरा हस्ताक्षर है, कागज़ पर हस्ताक्षर जैसा ही, और मैं यह दस्तावेज़ और इसकी कॉपी ईमेल से पाने के लिए सहमत हूँ।")


def _settings():
	return frappe.get_cached_doc("Dezino360 Settings")


def _check_user():
	if frappe.session.user == "Guest" or not (WORKSPACE_ROLES & set(frappe.get_roles())):
		frappe.throw(_("Please sign in to the workspace."), frappe.PermissionError)


def _ip():
	return (frappe.local.request_ip or "")[:60] if getattr(frappe.local, "request_ip", None) else ""


def _ua():
	try:
		return (frappe.request.headers.get("User-Agent") or "")[:400]
	except Exception:
		return ""


def _event(doc, event, email="", detail=""):
	doc.append("events", {"event": event, "at": now_datetime(), "email": email or "", "ip": _ip(), "user_agent": _ua(),
		"detail": (detail or "")[:140]})


def _save(doc):
	doc.flags.d360_contract_flow = True
	doc.flags.ignore_permissions = True
	doc.save()
	frappe.db.commit()


def sha256(text):
	return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


# ---- merge fields -------------------------------------------------------------------------------------------------------


def merge_values(reference_doctype, reference_name):
	"""The values a template can use, from the lead or deal (and the workspace settings). Everything is plain text."""
	ref = frappe.get_doc(reference_doctype, reference_name)
	s = _settings()
	first, last = ref.get("first_name") or "", ref.get("last_name") or ""
	if reference_doctype == "CRM Deal" and not first:
		contact = next((c for c in (ref.get("contacts") or []) if c.get("is_primary")), None) or (
			(ref.get("contacts") or [None])[0])
		if contact and contact.get("contact"):
			c = frappe.get_doc("Contact", contact.contact)
			first, last = c.first_name or "", c.last_name or ""
	value = ref.get("deal_value") or ref.get("annual_revenue") or ""
	currency = ref.get("currency") or frappe.db.get_single_value("FCRM Settings", "currency") or ""
	if value:
		value = f"{float(value):,.0f}" if currency != "INR" else _inr(float(value))
	name = " ".join(x for x in (first, last) if x).strip() or ref.get("lead_name") or ""
	return {
		"signer_name": name, "first_name": first, "last_name": last, "organization": ref.get("organization") or "",
		"email": ref.get("email") or "", "phone": ref.get("mobile_no") or ref.get("phone") or "",
		"city": ref.get("city_state") or "", "deal_value": str(value), "currency": currency,
		"business_name": s.business_name or "", "business_website": s.website or "",
		"today": getdate(nowdate()).strftime("%-d %B %Y"), "reference": reference_name,
	}


def _inr(v):
	"""Indian digit grouping: 3,85,000."""
	s = f"{int(round(v))}"
	if len(s) <= 3:
		return s
	head, tail = s[:-3], s[-3:]
	parts = []
	while len(head) > 2:
		parts.insert(0, head[-2:])
		head = head[:-2]
	if head:
		parts.insert(0, head)
	return ",".join(parts) + "," + tail


def clean(body):
	"""The contract text is shown on a public page: only safe HTML (no scripts, no event handlers)."""
	from frappe.utils.html_utils import sanitize_html

	return sanitize_html(body or "", linkify=False)


def fill(text, values):
	"""Replace {{field}} with the escaped value (no template engine: the text can't run code). Unknown fields stay visible."""
	# An empty value (e.g. no amount on a lead) stays as {{field}}, so it shows and Send refuses until a person fills it in.
	return MERGE.sub(lambda m: html.escape(str(values[m.group(1)])) if str(values.get(m.group(1)) or "").strip() else m.group(0),
		text or "")


# ---- workspace users: create, edit, send, countersign ---------------------------------------------------------------------


def _ref_allowed(reference_doctype, reference_name):
	if reference_doctype not in ("CRM Lead", "CRM Deal"):
		frappe.throw(_("Contracts are made from a lead or a deal."))
	if not frappe.has_permission(reference_doctype, "read", reference_name):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


@frappe.whitelist()
def overview(reference_doctype=None, reference_name=None):
	_check_user()
	filters = {}
	if reference_doctype and reference_name:
		_ref_allowed(reference_doctype, reference_name)
		filters = {"reference_doctype": reference_doctype, "reference_name": reference_name}
	contracts = frappe.get_all(DT, filters=filters, fields=["name", "title", "status", "signer_name", "signer_email",
		"reference_doctype", "reference_name", "modified", "countersigned_at", "final_pdf", "is_draft_wording"],
		order_by="modified desc", limit=100)
	templates = frappe.get_all(TEMPLATE, fields=["name", "language", "is_draft"], order_by="name")
	from dezino360 import ai

	return {"contracts": contracts, "templates": templates, "ai_on": ai.status()[0], "business": _settings().business_name}


@frappe.whitelist(methods=["POST"])
def create(reference_doctype, reference_name, template):
	_check_user()
	_ref_allowed(reference_doctype, reference_name)
	t = frappe.get_doc(TEMPLATE, template)
	values = merge_values(reference_doctype, reference_name)
	doc = frappe.get_doc({
		"doctype": DT, "title": f"{t.template_name}: {values['organization'] or values['signer_name'] or reference_name}"[:140],
		"template": t.name, "language": t.language, "is_draft_wording": t.is_draft, "status": "Draft",
		"reference_doctype": reference_doctype, "reference_name": reference_name, "signer_name": values["signer_name"],
		"signer_email": values["email"], "subject": fill(t.subject or t.template_name, values), "body": clean(fill(t.body, values)),
		"expires_on": add_days(nowdate(), LINK_DAYS), "token": frappe.generate_hash(length=40),
	})
	_event(doc, "Created", frappe.session.user, f"from template {t.name}")
	doc.insert(ignore_permissions=True)
	frappe.db.commit()
	return get(doc.name)


def _get_for_user(name, write=False):
	_check_user()
	doc = frappe.get_doc(DT, name)
	_ref_allowed(doc.reference_doctype, doc.reference_name)
	return doc


@frappe.whitelist()
def get(name):
	doc = _get_for_user(name)
	out = {k: doc.get(k) for k in ("name", "title", "status", "language", "is_draft_wording", "reference_doctype",
		"reference_name", "signer_name", "signer_email", "require_code", "expires_on", "subject", "body", "document_sha256",
		"sent_at", "viewed_at", "signed_name", "signed_at", "decline_reason", "countersigned_name", "countersigned_at",
		"final_pdf", "pdf_sha256")}
	out["events"] = [{k: e.get(k) for k in ("event", "at", "email", "ip", "detail")} for e in doc.events]
	out["sign_url"] = sign_url(doc) if doc.status in ("Sent", "Viewed") else ""
	return out


@frappe.whitelist(methods=["POST"])
def update_draft(name, title=None, signer_name=None, signer_email=None, subject=None, body=None, require_code=None,
		expires_on=None):
	doc = _get_for_user(name)
	if doc.status != "Draft":
		frappe.throw(_("Only a draft can be changed."))
	body = clean(body) if body is not None else None
	for k, v in (("title", title), ("signer_name", signer_name), ("signer_email", signer_email), ("subject", subject),
			("body", body), ("expires_on", expires_on)):
		if v is not None:
			doc.set(k, v)
	if require_code is not None:
		doc.require_code = cint(require_code)
	doc.save(ignore_permissions=True)
	frappe.db.commit()
	return get(doc.name)


@frappe.whitelist(methods=["POST"])
def ai_scope(name):
	"""An AI draft of the scope, from the lead or deal, put where the template says [[scope]] (part E: contract pre-fill)."""
	doc = _get_for_user(name)
	if doc.status != "Draft":
		frappe.throw(_("Only a draft can be changed."))
	from dezino360 import ai

	data = merge_values(doc.reference_doctype, doc.reference_name)
	if doc.reference_doctype == "CRM Lead":
		_l, more = ai._lead_data(doc.reference_name)
		data.update({"notes": more.get("notes"), "emails": more.get("emails")})
	else:
		data["notes"] = [frappe.utils.strip_html(n.content or "")[:1500] for n in frappe.get_all("FCRM Note", filters={
			"reference_doctype": "CRM Deal", "reference_docname": doc.reference_name}, fields=["content"], limit=6)]
	lang = "Hindi (formal आप)" if doc.language == "Hindi" else "English"
	try:
		out = ai.draft("contract", f"Write the 'scope' paragraph of a short business agreement in {lang}: what the customer asked "
			"for, in two to four plain sentences, from the CRM data only. No prices, dates or promises unless they are in the data.",
			data, {"type": "object", "properties": {"scope": {"type": "string"}}, "required": ["scope"],
				"additionalProperties": False}, 500)
	except ai.AIOff as e:
		frappe.throw(str(e))
	scope = html.escape(out.get("scope", "").strip())
	marked = f'<p><em>[{ai.LABEL}: check and edit]</em> {scope}</p>'
	body = doc.body or ""
	doc.body = body.replace("[[scope]]", marked) if "[[scope]]" in body else body + marked
	doc.save(ignore_permissions=True)
	frappe.db.commit()
	return get(doc.name)


def sign_url(doc):
	return get_url(f"/sign?t={doc.token}")


@frappe.whitelist(methods=["POST"])
def send(name):
	doc = _get_for_user(name)
	if doc.status != "Draft":
		frappe.throw(_("This contract has already been sent."))
	if not doc.signer_email or not frappe.utils.validate_email_address(doc.signer_email):
		frappe.throw(_("Add the signer's email address first."))
	if MERGE.search(doc.body or "") or "[[scope]]" in (doc.body or ""):
		frappe.throw(_("Some merge fields are still empty ({{...}} or [[scope]]). Fill them in first."))
	doc.document_sha256 = sha256(doc.body)
	doc.status, doc.sent_at = "Sent", now_datetime()
	if getdate(doc.expires_on or nowdate()) <= getdate(nowdate()):
		doc.expires_on = add_days(nowdate(), LINK_DAYS)
	_event(doc, "Sent", doc.signer_email, f"by {frappe.session.user}")
	_save(doc)
	_send_link(doc)
	return get(doc.name)


def _business():
	s = _settings()
	return s.business_name or "Dezino360", s.get("booking_logo") or ""


def _mail(recipients, subject, message, attachments=None):
	"""Through the workspace's own email rules (a demo's allow-list, the catcher, SES). Sent now, not on the hourly queue."""
	mail.send(recipients=recipients, subject=subject, message=message, attachments=attachments, now=True)


def _send_link(doc):
	business, _logo = _business()
	hi = doc.language == "Hindi"
	if hi:
		msg = (f"<p>नमस्ते {html.escape(doc.signer_name or '')},</p><p>{html.escape(business)} ने आपको "
			f"“{html.escape(doc.title)}” देखने और हस्ताक्षर करने के लिए भेजा है।</p>"
			f'<p><a href="{sign_url(doc)}">दस्तावेज़ खोलें और हस्ताक्षर करें</a></p>'
			f"<p>यह लिंक {getdate(doc.expires_on).strftime('%-d %B %Y')} तक काम करेगा। कृपया इसे किसी के साथ साझा न करें।</p>")
	else:
		msg = (f"<p>Hello {html.escape(doc.signer_name or '')},</p><p>{html.escape(business)} has sent you "
			f"“{html.escape(doc.title)}” to review and sign.</p>"
			f'<p><a href="{sign_url(doc)}">Open and sign the document</a></p>'
			f"<p>The link works until {getdate(doc.expires_on).strftime('%-d %B %Y')}. Please don't share it.</p>")
	_mail([doc.signer_email], doc.subject or doc.title, msg)


@frappe.whitelist(methods=["POST"])
def countersign(name, typed_name, signature):
	doc = _get_for_user(name)
	if doc.status != "Signed" or doc.countersigned_at:
		frappe.throw(_("Only a contract the other side has signed can be countersigned, once."))
	typed_name = (typed_name or "").strip()
	if len(typed_name) < 2:
		frappe.throw(_("Type your name."))
	_check_signature(signature)
	doc.countersigned_by, doc.countersigned_name, doc.countersignature = frappe.session.user, typed_name[:140], signature
	doc.countersigned_at = now_datetime()
	_event(doc, "Countersigned", frappe.session.user, typed_name[:140])
	_save(doc)
	finish(doc)
	return get(doc.name)


# ---- the signer (no login: the private link is the key) -------------------------------------------------------------------


def by_token(token):
	if not token or len(token) < 30 or not re.fullmatch(r"[0-9a-f]+", token):
		return None
	name = frappe.db.get_value(DT, {"token": token})
	return frappe.get_doc(DT, name) if name else None


def _open_for_signing(doc):
	if doc.status in ("Sent", "Viewed") and getdate(doc.expires_on) < getdate(nowdate()):
		expire(doc)
	if doc.status not in ("Sent", "Viewed"):
		frappe.throw(_("This document can't be signed any more ({0}).").format(_(doc.status)))


def page_context(token):
	"""For the signing page (www/sign.py)."""
	doc = by_token(token)
	if not doc or doc.status == "Draft":
		return None
	if doc.status in ("Sent", "Viewed") and getdate(doc.expires_on) < getdate(nowdate()):
		expire(doc)
	preview = frappe.session.user != "Guest" and bool(WORKSPACE_ROLES & set(frappe.get_roles()))  # the team checking the link
	if preview:
		pass
	elif doc.status == "Sent":
		doc.status, doc.viewed_at = "Viewed", now_datetime()
		_event(doc, "Viewed", doc.signer_email)
		_save(doc)
	elif doc.status == "Viewed" and len([e for e in doc.events if e.event == "Viewed"]) < 20:
		_event(doc, "Viewed", doc.signer_email)
		_save(doc)
	business, logo = _business()
	return {"doc": doc, "business": business, "logo": logo, "hindi": doc.language == "Hindi",
		"consent": CONSENT_HI if doc.language == "Hindi" else CONSENT_EN}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=5, seconds=600)
def send_code(token):
	doc = by_token(token)
	if not doc:
		frappe.throw(_("This link isn't valid."))
	_open_for_signing(doc)
	if not doc.require_code:
		return {"ok": True}
	code = f"{secrets.randbelow(1_000_000):06d}"
	doc.code_hash = sha256(f"{doc.name}:{code}")
	doc.code_expires = frappe.utils.add_to_date(now_datetime(), minutes=CODE_MINUTES)
	doc.code_tries = 0
	_event(doc, "Code sent", doc.signer_email)
	_save(doc)
	business, _logo = _business()
	_mail([doc.signer_email], f"{business}: your signing code {code}" if doc.language != "Hindi" else f"{business}: आपका कोड {code}",
		f"<p>Your code to sign “{html.escape(doc.title)}”: <strong>{code}</strong>. It works for {CODE_MINUTES} minutes.</p>")
	return {"ok": True}


def _check_signature(signature):
	if not signature or not signature.startswith("data:image/png;base64,") or len(signature) > MAX_SIGNATURE:
		frappe.throw(_("Please draw your signature."))
	try:
		raw = base64.b64decode(signature.split(",", 1)[1], validate=True)
	except Exception:
		frappe.throw(_("Please draw your signature."))
	if not raw.startswith(b"\x89PNG") or len(raw) < 200:
		frappe.throw(_("Please draw your signature."))


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=10, seconds=600)
def sign(token, typed_name, signature, consent, code=None):
	doc = by_token(token)
	if not doc:
		frappe.throw(_("This link isn't valid."))
	_open_for_signing(doc)
	if not cint(consent):
		frappe.throw(_("Please tick the box to agree to sign electronically."))
	typed_name = (typed_name or "").strip()
	if len(typed_name) < 2:
		frappe.throw(_("Please type your full name."))
	_check_signature(signature)
	if sha256(doc.body) != doc.document_sha256:
		frappe.throw(_("This document has changed since it was sent and can't be signed."))
	if doc.require_code:
		if cint(doc.code_tries) >= 5 or not doc.code_hash or not doc.code_expires or now_datetime() > doc.code_expires:
			frappe.throw(_("Ask for a new code."))
		if sha256(f"{doc.name}:{(code or '').strip()}") != doc.code_hash:
			doc.code_tries = cint(doc.code_tries) + 1
			_save(doc)
			frappe.throw(_("That code isn't right."))
		_event(doc, "Code checked", doc.signer_email)
		doc.code_hash = ""
	doc.signed_name, doc.signature, doc.signed_at = typed_name[:140], signature, now_datetime()
	doc.signed_ip, doc.signed_ua, doc.status = _ip(), _ua(), "Signed"
	_event(doc, "Signed", doc.signer_email, f"typed name: {typed_name[:100]}; consent to sign electronically given")
	_save(doc)
	_tell_workspace(doc, "signed", "Open it in the Hub (/contracts) to countersign; both sides then get the signed PDF.")
	return {"ok": True}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=5, seconds=600)
def decline(token, reason=None):
	doc = by_token(token)
	if not doc:
		frappe.throw(_("This link isn't valid."))
	_open_for_signing(doc)
	doc.status, doc.decline_reason = "Declined", (reason or "").strip()[:1000]
	_event(doc, "Declined", doc.signer_email, (reason or "")[:120])
	_save(doc)
	_tell_workspace(doc, "declined", f"Reason given: {html.escape(doc.decline_reason) or '(none)'}")
	return {"ok": True}


def _tell_workspace(doc, what, extra):
	to = _settings().get("alert_to")
	if to:
		try:
			_mail([to], f"Contract {what}: {doc.title}", f"<p>{html.escape(doc.signer_name or doc.signer_email)} {what} "
				f"“{html.escape(doc.title)}” ({doc.name}).</p><p>{extra}</p>")
		except Exception:
			frappe.log_error(title=f"Dezino360 contract: '{what}' alert not sent")


def expire(doc):
	doc.status = "Expired"
	_event(doc, "Expired", "", f"link expired on {doc.expires_on}")
	_save(doc)


def expire_old():
	"""Daily: unsigned links past their date become Expired."""
	for name in frappe.get_all(DT, filters={"status": ["in", ["Sent", "Viewed"]], "expires_on": ["<", nowdate()]}, pluck="name"):
		expire(frappe.get_doc(DT, name))


# ---- the signed PDF with its certificate ---------------------------------------------------------------------------------


def final_html(doc):
	business, logo = _business()
	esc = html.escape
	fmt = lambda d: format_datetime(d, "d MMM yyyy, HH:mm:ss") + " (UTC)" if d else ""  # noqa: E731
	rows = "".join(f"<tr><td>{esc(e.event)}</td><td>{fmt(e.at)}</td><td>{esc(e.email or '')}</td><td>{esc(e.ip or '')}</td>"
		f"<td class='ua'>{esc((e.user_agent or '')[:160])}</td><td>{esc(e.detail or '')}</td></tr>" for e in doc.events)
	draft = '<p class="draft">DRAFT WORDING</p>' if doc.is_draft_wording else ""
	logo_tag = f'<img src="{get_url(logo)}" style="height:36px">' if logo else ""
	font = "'Raleway', 'DejaVu Sans', 'Lohit Devanagari', sans-serif"
	return f"""<!doctype html><html><head><meta charset="utf-8"><style>
body{{font-family:{font};font-size:12px;color:#222;line-height:1.5}} h1{{font-size:18px;color:#3d0026}}
h2{{font-size:14px;color:#3d0026;margin-top:18px}} .draft{{color:#a00;font-weight:bold}}
table{{border-collapse:collapse;width:100%;font-size:9.5px}} td,th{{border:1px solid #ccc;padding:3px;vertical-align:top}}
.ua{{word-break:break-all;max-width:180px}} .sig img{{height:60px}} .page{{page-break-before:always}}
</style></head><body>
<div>{logo_tag} <strong>{esc(business)}</strong></div>{draft}
<h1>{esc(doc.title)}</h1>
<div class="body">{doc.body}</div>
<h2>Signatures</h2>
<table><tr><th>Signed by</th><th>Signature</th><th>When</th></tr>
<tr><td>{esc(doc.signed_name or '')}<br>{esc(doc.signer_email or '')}</td><td class="sig"><img src="{doc.signature}"></td><td>{fmt(doc.signed_at)}</td></tr>
<tr><td>{esc(doc.countersigned_name or '')}<br>for {esc(business)}</td><td class="sig"><img src="{doc.countersignature}"></td><td>{fmt(doc.countersigned_at)}</td></tr>
</table>
<div class="page"><h1>Certificate of signing</h1>
<p>Document: {esc(doc.title)} ({doc.name})<br>Business: {esc(business)}<br>Signer: {esc(doc.signed_name or '')} &lt;{esc(doc.signer_email or '')}&gt;<br>
Countersigned by: {esc(doc.countersigned_name or '')} ({esc(doc.countersigned_by or '')})<br>
SHA-256 of the document text as sent and signed: <code>{doc.document_sha256}</code><br>
Signing method: private email link, consent to sign electronically, typed name and drawn signature{', and a code sent by email' if doc.require_code else ''}.</p>
<h2>Audit trail</h2><table><tr><th>Event</th><th>Time</th><th>Email</th><th>IP address</th><th>Browser</th><th>Detail</th></tr>{rows}</table>
</div></body></html>"""


def finish(doc):
	"""Make the signed PDF, keep it (private file on the contract), and email it to both sides."""
	from frappe.utils.pdf import get_pdf

	pdf = get_pdf(final_html(doc), {"page-size": "A4", "margin-top": "14mm", "margin-bottom": "14mm"})
	digest = hashlib.sha256(pdf).hexdigest()
	fname = f"{re.sub(r'[^A-Za-z0-9-]+', '-', doc.title)[:60]}-{doc.name}-signed.pdf"
	f = frappe.get_doc({"doctype": "File", "file_name": fname, "content": pdf, "is_private": 1, "attached_to_doctype": DT,
		"attached_to_name": doc.name, "attached_to_field": "final_pdf"}).insert(ignore_permissions=True)
	doc.final_pdf, doc.pdf_sha256 = f.file_url, digest
	to = [doc.signer_email]
	alert = _settings().get("alert_to")
	who = None
	if doc.countersigned_by and doc.countersigned_by not in ("Administrator", "Guest"):
		who = frappe.db.get_value("User", doc.countersigned_by, "email")
	for x in (alert, who):
		if x and x not in to:
			to.append(x)
	_event(doc, "Copies sent", ", ".join(to)[:140], f"PDF SHA-256 {digest[:16]}...")
	_save(doc)
	business, _logo = _business()
	_mail(to, f"Signed: {doc.title}", f"<p>“{html.escape(doc.title)}” is signed by both sides. The signed copy, with its "
		f"certificate page, is attached.</p><p>{html.escape(business)}<br>SHA-256 of the PDF: <code>{digest}</code></p>",
		attachments=[{"fname": fname, "fcontent": pdf}])


# ---- sample templates (per workspace, put in place after every migrate) -----------------------------------------------

PLUMBING_SERVICE = """<p><strong>Service agreement (Sample)</strong></p>
<p>Date: {{today}}</p>
<p>Between <strong>{{business_name}}</strong> ("we") and <strong>{{signer_name}}</strong> ({{email}}) ("you").</p>
<p><strong>1. The work.</strong> [[scope]]</p>
<p><strong>2. Price.</strong> As in the written quote we gave you for this job. Any extra work is agreed with you before we do it.</p>
<p><strong>3. Access and timing.</strong> You give us safe access to the work area at the agreed time. If we can't get in, we may
need to rebook.</p>
<p><strong>4. Payment.</strong> Due on completion unless the quote says otherwise.</p>
<p><strong>5. Warranty.</strong> Our workmanship is covered as set out in the quote, and your rights under consumer law are not
affected.</p>
<p><strong>6. Cancelling.</strong> Please give us at least 24 hours' notice to change or cancel a booking.</p>
<p>This is a sample agreement for a demo. Signed electronically by both parties.</p>"""

FLAMCO_EN = """<p><strong>Quotation acceptance (Sample)</strong></p>
<p>Date: {{today}}</p>
<p>Customer: <strong>{{organization}}</strong>, represented by <strong>{{signer_name}}</strong> ({{email}}).<br>
Supplier: <strong>{{business_name}}</strong>.</p>
<p>We accept the supplier's quotation for the goods below, for a total of <strong>{{currency}} {{deal_value}}</strong>
(taxes, freight and installation as stated in the quotation).</p>
<p><strong>Goods and scope:</strong> [[scope]]</p>
<p><strong>Delivery:</strong> as stated in the quotation, from the date the order and any advance are received.<br>
<strong>Payment:</strong> as stated in the quotation.<br>
<strong>Warranty and spare parts:</strong> as stated in the quotation.</p>
<p>Any change to the quantity, model or delivery is agreed in writing by both sides.</p>
<p>This is a sample document for a demo. Signed electronically by both parties.</p>"""

FLAMCO_HI = """<p><strong>कोटेशन स्वीकृति (सैंपल)</strong></p>
<p>तारीख़: {{today}}</p>
<p>ग्राहक: <strong>{{organization}}</strong>, जिनकी ओर से <strong>{{signer_name}}</strong> ({{email}})।<br>
सप्लायर: <strong>{{business_name}}</strong>।</p>
<p>हम नीचे दिए गए सामान के लिए सप्लायर का कोटेशन स्वीकार करते हैं, कुल <strong>{{currency}} {{deal_value}}</strong>
(टैक्स, भाड़ा और इंस्टॉलेशन कोटेशन के अनुसार)।</p>
<p><strong>सामान और काम:</strong> [[scope]]</p>
<p><strong>डिलीवरी:</strong> कोटेशन के अनुसार, ऑर्डर और एडवांस मिलने की तारीख़ से।<br>
<strong>भुगतान:</strong> कोटेशन के अनुसार।<br>
<strong>वारंटी और स्पेयर पार्ट्स:</strong> कोटेशन के अनुसार।</p>
<p>मात्रा, मॉडल या डिलीवरी में कोई भी बदलाव दोनों पक्ष लिखित में तय करेंगे।</p>
<p>यह डेमो के लिए एक सैंपल दस्तावेज़ है। दोनों पक्षों ने इलेक्ट्रॉनिक रूप से हस्ताक्षर किए।</p>"""


def samples():
	industry = (frappe.conf.get("dezino360_demo_industry") or "").lower()
	if "burner" in industry:
		return [("Quotation acceptance (English)", "English", 0, "Quotation acceptance: {{organization}}", FLAMCO_EN),
			("Quotation acceptance (Hindi)", "Hindi", 1, "कोटेशन स्वीकृति: {{organization}}", FLAMCO_HI)]
	if "plumb" in industry:
		return [("Service agreement", "English", 0, "Your service agreement with {{business_name}}", PLUMBING_SERVICE)]
	return []


def install_samples():
	"""After every migrate: a demo's sample templates, added once (never overwritten: a workspace may have edited them)."""
	if not frappe.db.exists("DocType", TEMPLATE):
		return
	for name, lang, draft, subject, body in samples():
		if not frappe.db.exists(TEMPLATE, name):
			frappe.get_doc({"doctype": TEMPLATE, "template_name": name, "language": lang, "is_draft": draft, "subject": subject,
				"body": body}).insert(ignore_permissions=True)


# ---- templates, from the /contracts page ----------------------------------------------------------------------------------


@frappe.whitelist()
def get_template(name):
	_check_user()
	t = frappe.get_doc(TEMPLATE, name)
	return {k: t.get(k) for k in ("name", "template_name", "language", "is_draft", "subject", "body")}


@frappe.whitelist(methods=["POST"])
def save_template(template_name, language="English", is_draft=0, subject="", body="", name=None):
	_check_user()
	if language not in ("English", "Hindi"):
		frappe.throw(_("Language must be English or Hindi."))
	vals = {"language": language, "is_draft": cint(is_draft), "subject": (subject or "")[:140], "body": clean(body)}
	if name and frappe.db.exists(TEMPLATE, name):
		t = frappe.get_doc(TEMPLATE, name)
		t.update(vals)
		t.save(ignore_permissions=True)
	else:
		t = frappe.get_doc({"doctype": TEMPLATE, "template_name": (template_name or "").strip()[:100], **vals})
		t.insert(ignore_permissions=True)
	frappe.db.commit()
	return get_template(t.name)


DEAL_SCRIPT_NAME = "Dezino360 Contracts (Deal)"
DEAL_SCRIPT = r"""// Dezino360: contracts with e-signature from a deal (owner, 3 Dec 2026; part F).
function setupForm({ doc }) {
  return { actions: [{ label: "Contract", onClick: () => window.open("/contracts?dt=CRM%20Deal&dn=" + encodeURIComponent(doc.name), "_blank") }] };
}
"""


def install():
	"""After every migrate: the deal page's Contract button and a demo's sample templates."""
	install_samples()
	if not frappe.db.exists("DocType", "CRM Form Script"):
		return
	vals = {"dt": "CRM Deal", "view": "Form", "enabled": 1, "script": DEAL_SCRIPT}
	if frappe.db.exists("CRM Form Script", DEAL_SCRIPT_NAME):
		doc = frappe.get_doc("CRM Form Script", DEAL_SCRIPT_NAME)
		if doc.script != DEAL_SCRIPT or not doc.enabled:
			doc.update(vals)
			doc.save(ignore_permissions=True)
	else:
		frappe.get_doc({"doctype": "CRM Form Script", **vals}).insert(ignore_permissions=True, set_name=DEAL_SCRIPT_NAME)
