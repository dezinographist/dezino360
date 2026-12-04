import frappe
from frappe import _
from frappe.model.document import Document

# Everything a follow-up email shows; none of it is typed into the email itself.
FOLLOW_UP_FIELDS = {
	"business_name": "Business name",
	"website": "Website",
	"sender_name": "Signature",
	"booking_url": "Booking link",
	"postal_address": "Postal address",
}
# Each workspace writes its own three emails (owner, 1 Nov 2026); only the agency site starts
# with texts filled in (the live Worker's, in crm_setup.DEFAULT_FOLLOW_UPS).
for _n in (1, 2, 3):
	FOLLOW_UP_FIELDS.update(
		{f"fu{_n}_subject": f"Follow-up {_n} subject", f"fu{_n}_body": f"Follow-up {_n} body", f"fu{_n}_button": f"Follow-up {_n} button text"}
	)


# The instant reply (day 0): its own texts, plus the follow-ups' names, links and address.
INSTANT_REPLY_FIELDS = {
	**{f: l for f, l in FOLLOW_UP_FIELDS.items() if not f.startswith("fu")},
	"ir_subject": "Instant reply subject",
	"ir_body": "Instant reply body",
	"ir_button": "Instant reply button text",
}


def is_filled(value):
	"""True if a setting has visible text (a text editor's empty value is just HTML tags)."""
	from frappe.utils import strip_html

	return bool(strip_html(value or "").strip())


class Dezino360Settings(Document):
	def validate(self):
		from dezino360 import ses

		ses.resumed(self)
		if self.follow_ups:
			missing = [label for field, label in FOLLOW_UP_FIELDS.items() if not is_filled(self.get(field))]
			if missing:
				frappe.throw(
					_("Follow-ups can't be switched on until these are filled in: {0}").format(", ".join(missing))
				)
		if (self.follow_ups or self.instant_reply) and not self.lead_emails_from:
			frappe.throw(
				_("Set \"Only for leads created from\" (the switch time) before switching on the instant reply or follow-ups.")
			)
		if self.instant_reply:
			missing = [label for field, label in INSTANT_REPLY_FIELDS.items() if not is_filled(self.get(field))]
			if missing:
				frappe.throw(_("The instant reply can't be switched on until these are filled in: {0}").format(", ".join(missing)))
			drafts = [label for field, label in {**INSTANT_REPLY_FIELDS, "ir_after_button": "Instant reply text after the button"}.items()
				if "DRAFT" in (self.get(field) or "")]
			if drafts:
				frappe.throw(_("The instant reply can't be switched on while these still say DRAFT: {0}").format(", ".join(drafts)))
		if self.booking_enabled:
			missing = [label for field, label in {"booking_title": "Call name", "business_name": "Business name",
				"booking_time_zone": "Time zone", "booking_days": "Days", "privacy_url": "Privacy policy link"}.items() if not is_filled(self.get(field))]
			if self.calendar_provider == "Google Calendar" and not is_filled(self.google_calendar_id):
				missing.append("Google calendar ID")
			# Owner, 1 Nov 2026: no booking page without the bot check.
			if not is_filled(self.turnstile_site_key):
				missing.append("Turnstile site key")
			elif not frappe.conf.get("dezino360_turnstile_secret"):
				missing.append("Turnstile secret (run hub-site-secret on the server)")
			if missing:
				frappe.throw(_("The booking page can't be switched on until these are filled in: {0}").format(", ".join(missing)))
			self.check_time_zone()
		if self.voice_enabled:
			missing = [label for field, label in {"booking_title": "Call name", "business_name": "Business name",
				"booking_time_zone": "Time zone", "booking_days": "Days", "voice_facts": "Receptionist facts",
				"voice_emergency_number": "Emergency number"}.items() if not is_filled(self.get(field))]
			if not frappe.conf.get("dezino360_voice_secret"):
				missing.append("the receptionist link (run hub-voice-link on the server)")
			if missing:
				frappe.throw(_("The receptionist can't be switched on until these are filled in: {0}").format(", ".join(missing)))
			self.check_time_zone()
		self.check_welcome()
		self.check_voices()

	def on_update(self):
		# The footer's "Source code" link shows at once on cached pages too.
		from frappe.website.utils import clear_cache

		clear_cache()

	def check_welcome(self):
		"""Every call starts by saying it's an AI and that it's recorded (guardrails; owner, 1 Dec 2026)."""
		import re

		w = " ".join((self.voice_welcome or "").split())
		self.voice_welcome = w
		if w and not (re.search(r"\bAI\b", w) and re.search(r"\brecorded\b", w, re.I)):
			frappe.throw(_("The welcome line must say the receptionist is an AI assistant and that the call is recorded."))

	def check_voices(self):
		"""The receptionist's voices (owner, 3 Dec 2026: Deepgram only): a Deepgram voice name for its language, speed 0.7-1.5."""
		from frappe.utils import flt

		from dezino360 import languages

		for code, label in (("en", _("English")), ("hi", _("Hindi"))):
			name = (self.get(f"voice_voice_{code}") or "").strip().lower()
			if name and not languages.VOICE_FORM[code].match(name):
				frappe.throw(_("The {0} voice must be a Deepgram {0} voice name, for example {1}.").format(
					label, languages.DEFAULT_VOICES[code][0]))
			self.set(f"voice_voice_{code}", name)
			speed = self.get(f"voice_speed_{code}")
			if speed not in (None, "") and flt(speed) and not languages.SPEED_RANGE[0] <= flt(speed) <= languages.SPEED_RANGE[1]:
				frappe.throw(_("The {0} voice speed must be between 0.7 and 1.5.").format(label))

	def check_time_zone(self):
		try:
			from zoneinfo import ZoneInfo

			ZoneInfo(self.booking_time_zone.strip())
		except Exception:
			frappe.throw(_("Time zone {0} isn't a known time zone (e.g. Australia/Adelaide).").format(self.booking_time_zone))
