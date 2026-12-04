import frappe
from frappe.model.document import Document


class DezinoContract(Document):
	"""Sent contracts can't be edited; signed or declined ones can't be deleted (part F)."""

	def validate(self):
		if not self.is_new() and self.status != "Draft" and not self.flags.d360_contract_flow:
			before = self.get_doc_before_save()
			if before and any(before.get(k) != self.get(k) for k in ("body", "signer_email", "signer_name", "subject", "title")):
				frappe.throw("A contract can't be changed once it has been sent.")

	def on_trash(self):
		if self.status in ("Signed", "Declined") or self.countersigned_at:
			frappe.throw("A signed or declined contract is a record and can't be deleted.")
