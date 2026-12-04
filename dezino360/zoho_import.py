"""Cutover step 1: import Dezino360's earlier Zoho leads into the agency site (owner, 13 Nov 2026).

Fed by infra/zoho/import-leads.sh (it reads Zoho read-only through the website Worker's own Zoho access) through
/srv/hub/frappe/hub-import-zoho-leads. One JSON object per line. A dry run changes nothing and says what it would do.

Each lead comes in:
- with its Zoho name, phone, email, source and status (Test and Junk Lead are skipped: owner, 7 Nov 2026);
- consent off ("not asked");
- with a note "Imported from Zoho" carrying the Zoho lead ID, its date and its description, so the batch can be told
  apart.

A lead whose Zoho ID is already noted, or whose email or phone is already in the Hub, is not imported twice.
"""

import json

import frappe
from frappe.utils import escape_html

NOTE_TITLE = "Imported from Zoho"
SKIP_STATUSES = {"Test", "Junk Lead"}
SOURCES = {"AI Receptionist", "Website Form", "Chat", "Phone", "Booking", "Meta Lead Ad", "Manual"}


def leads(lines, dry_run=True):
	from dezino360.intake import clean, find_duplicate

	out = {"read": 0, "imported": 0, "skipped_status": 0, "already_in_hub": 0, "would_import": [], "problems": []}
	for line in lines:
		line = line.strip()
		if not line:
			continue
		out["read"] += 1
		try:
			z = json.loads(line)
		except ValueError:
			out["problems"].append("a line that isn't JSON")
			continue
		if z.get("status") in SKIP_STATUSES:
			out["skipped_status"] += 1
			continue
		zid = clean(z.get("zoho_id"), 40)
		email, phone = clean(z.get("email")).lower(), clean(z.get("phone"), 40)
		noted = frappe.db.exists("FCRM Note", {"title": NOTE_TITLE, "content": ["like", f"%Zoho lead {zid}%"]}) if zid else None
		if noted or find_duplicate(email, phone):
			out["already_in_hub"] += 1
			continue
		first, _, last = clean(z.get("name")).partition(" ")
		source = z.get("source") if z.get("source") in SOURCES else "Manual"
		fields = {
			"first_name": first or "Zoho lead",
			"last_name": last,
			"email": email or None,
			"mobile_no": phone or None,
			"source": source,
			"consent_to_contact": 0,
			"market": "Australia" if phone.startswith("+61") else None,
		}
		out["would_import"].append({k: v for k, v in fields.items() if v not in (None, "")})
		if dry_run:
			continue
		doc = frappe.get_doc({"doctype": "CRM Lead", **{k: v for k, v in fields.items() if v not in (None, "")}})
		doc.insert(ignore_permissions=True)
		text = f"Zoho lead {zid}, created in Zoho {clean(z.get('created'))}, status {z.get('status') or 'none'}."
		if z.get("description"):
			text += "\n" + str(z["description"])[:2000]
		frappe.get_doc({"doctype": "FCRM Note", "title": NOTE_TITLE, "content": escape_html(text).replace("\n", "<br>"),
			"reference_doctype": "CRM Lead", "reference_docname": doc.name}).insert(ignore_permissions=True)
		out["imported"] += 1
	if not dry_run:
		frappe.db.commit()
	return out
