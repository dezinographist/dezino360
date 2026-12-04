import frappe
from frappe.model.document import Document


class DezinoConsoleAction(Document):
	"""One Agency Console action (owner, 3 Dec 2026): who asked, when, what, and the result. Kept: never deleted."""

	def on_trash(self):
		frappe.throw("Console actions are a permanent log and can't be deleted.")
