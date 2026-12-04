"""Cutover step 4: carry the website Worker's unsubscribes over to the Hub.

Everyone who unsubscribed from the Worker's follow-up emails (its `/u` page, lead status
"unsubscribed" in its own lead table) gets "no consent" on their lead here, so the Hub's
follow-ups never write to them. Run once, before the Hub's follow-ups switch on, by
`/srv/hub/frappe/hub-carry-over-unsubscribes` (fed from the Mac by
`infra/carry-over-unsubscribes.sh`). A dry run changes nothing and only counts. Counts only:
no email address is ever printed or logged.
"""

import frappe
from frappe import _

NOTE = _("Unsubscribed from the website's follow-up emails before the switch to the Hub (carried over from the Worker).")


def unsubscribes(emails, dry_run=True):
	"""Consent off on every lead with one of these emails. Returns the counts."""
	wanted = sorted({(e or "").strip().lower() for e in emails if e and "@" in e})
	counts = {"addresses": len(wanted), "turned_off": 0, "already_off": 0, "not_in_hub": 0}
	for email in wanted:
		leads = frappe.get_all("CRM Lead", filters={"email": email}, fields=["name", "consent_to_contact"])
		if not leads:
			counts["not_in_hub"] += 1
			continue
		for lead in leads:
			if not lead.consent_to_contact:
				counts["already_off"] += 1
				continue
			counts["turned_off"] += 1
			if not dry_run:
				frappe.db.set_value("CRM Lead", lead.name, {"consent_to_contact": 0, "consent_timestamp": None})
				frappe.get_doc("CRM Lead", lead.name).add_comment("Info", NOTE)
	if not dry_run:
		frappe.db.commit()
	return counts
