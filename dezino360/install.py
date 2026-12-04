"""Settings every Dezino360 site gets: no error details for visitors, no sign-ups, no
email-link login, no usage reports to Frappe, the brand, and the Dezino360 CRM set-up.

Runs after install and after every migrate, so a setting changed by hand is put back.
"""

import frappe
from frappe.utils import cint

LOGO = "/assets/dezino360/images/logo.svg"
AGENCY_ROLE = "Dezino Agency"
MEMBER_ROLE = "Dezino Workspace Member"


def after_install():
	apply_site_settings()


def after_migrate():
	apply_site_settings()


def apply_site_settings():
	ensure_role(AGENCY_ROLE, desk_access=1)
	ensure_role(MEMBER_ROLE, desk_access=0)
	harden()
	brand()
	lead_email_defaults()
	from dezino360 import crm_setup

	crm_setup.apply()
	from dezino360 import ai

	ai.install_form_script()  # the lead page's AI buttons and Contract button (owner, 3 Dec 2026)
	from dezino360 import contracts

	contracts.install()  # the deal page's Contract button and a demo's sample contract templates (part F)
	frappe.db.commit()


def ensure_role(role, desk_access):
	if not frappe.db.exists("Role", role):
		frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": desk_access}).insert(
			ignore_permissions=True
		)


def harden():
	# Visitors never see stack traces; admins still find them under Error Log.
	frappe.db.set_single_value("System Settings", "allow_error_traceback", 0)
	frappe.db.set_single_value("Website Settings", "disable_signup", 1)
	# Owner, 1 Nov 2026: no "Login with Email Link". Email is test-only for now, and on a
	# workspace the link would skip the front door.
	frappe.db.set_single_value("System Settings", "login_with_email_link", 0)
	frappe.db.set_single_value("System Settings", "enable_telemetry", 0)


def brand():
	frappe.db.set_single_value("System Settings", "app_name", "Dezino360")
	frappe.db.set_single_value(
		"Website Settings",
		{
			"app_name": "Dezino360",
			"app_logo": LOGO,
			"splash_image": LOGO,
			"brand_html": f'<img src="{LOGO}" alt="Dezino360" class="d360-brand-logo">',
			"show_footer_on_login": 1,
		},
	)
	frappe.db.set_single_value("Navbar Settings", "app_logo", LOGO)
	if frappe.db.exists("DocType", "FCRM Settings"):
		name = "Dezino360"
		if cint(frappe.conf.get("dezino360_demo")):  # a DEMO workspace says so in the CRM's sidebar (demo.py)
			business = frappe.db.get_single_value("Dezino360 Settings", "business_name") or "Sample business"
			name = f"{business} · Demo"
		frappe.db.set_single_value("FCRM Settings", {"brand_name": name, "brand_logo": LOGO, "favicon": FAVICON})
		crm_menu()
	brand_everywhere()


# Part B (owner, 3 Dec 2026): Dezino360 everywhere, no upstream names, links or help on screen. Runs after every migrate,
# on every workspace, so it survives updates and reaches new workspaces (hub-new-client / hub-new-demo migrate too).
FAVICON = "/assets/dezino360/images/favicon.ico"
ABOUT = "/about-dezino360"
# CRM user menu: hidden standard items (the upstream app switcher, sign-in to the upstream cloud, upstream's About).
CRM_HIDDEN = ("app_selector", "login_to_fc", "about")
# Desk menus: the help menu (upstream docs, forum, support) and the upstream About dialog are hidden.
DESK_HIDDEN_SETTINGS = ("About", "Frappe Support", "Apps")


def brand_everywhere():
	frappe.db.set_single_value("Website Settings", {"favicon": FAVICON, "title_prefix": "Dezino360"})
	# The CRM's first-run wizard (upstream artwork, an email-provider picker, "share usage data") is never shown:
	# workspaces are set up by the Hub itself (hub-new-client / hub-new-demo). Part B check, 3 Dec 2026.
	if frappe.db.exists("DocType", "FCRM Settings") and frappe.get_meta("FCRM Settings").has_field("setup_completed"):
		frappe.db.set_single_value("FCRM Settings", "setup_completed", 1)
	# System emails: no "Sent via ..." footer.
	frappe.db.set_single_value("System Settings", "disable_standard_email_footer", 1)
	frappe.db.set_default("disable_standard_email_footer", "1")
	navbar = frappe.get_single("Navbar Settings")
	changed = False
	for row in navbar.help_dropdown:
		if not row.hidden:
			row.hidden, changed = 1, True
	for row in navbar.settings_dropdown:
		if row.item_label in DESK_HIDDEN_SETTINGS and not row.hidden:
			row.hidden, changed = 1, True
	if not any(r.route == ABOUT for r in navbar.settings_dropdown):
		navbar.append("settings_dropdown", {"item_label": "About Dezino360", "item_type": "Route", "route": ABOUT})
		changed = True
	if changed:
		navbar.flags.ignore_permissions = True
		navbar.save()


def crm_menu():
	s = frappe.get_single("FCRM Settings")
	changed = False
	for row in s.dropdown_items:
		if row.name1 in CRM_HIDDEN and not row.hidden:
			row.hidden, changed = 1, True
	if not any(r.route == ABOUT for r in s.dropdown_items):
		at = next((i for i, r in enumerate(s.dropdown_items) if r.name1 == "separator"), len(s.dropdown_items))
		row = s.append("dropdown_items", {"name1": "about_dezino360", "label": "About", "type": "Route", "route": ABOUT,
			"icon": "info", "open_in_new_window": 1})
		s.dropdown_items.remove(row)
		s.dropdown_items.insert(at, row)
		for i, r in enumerate(s.dropdown_items, 1):
			r.idx = i
		changed = True
	if changed:
		s.flags.ignore_permissions = True
		s.save()


def lead_email_defaults():
	"""Fill in empty Dezino360 Settings once. The on/off switches start off and are never changed
	here. Only the agency site gets Dezino360's own details; a client workspace gets its business
	name from hub-new-client and the rest from its own settings page."""
	from dezino360.crm_setup import owner_email
	from dezino360.workspaces import is_agency_site

	defaults = {
		"alert_to": owner_email(),
		# Booking rules (owner-confirmed, 1 Nov 2026); each workspace can change its own.
		"calendar_provider": "Test calendar (stand-in)",
		"booking_time_zone": "Australia/Adelaide",
		"booking_days": "Mon,Tue,Wed,Thu,Fri",
		"booking_start": "06:00:00",
		"booking_end": "10:00:00",
		"meeting_minutes": 15,
		"notice_hours": 4,
		"days_ahead": 30,
		# AI receptionist (phase 7): each workspace sets its own; the agency's line is US.
		"voice_language": "English (US)",
		"voice_emergency_number": "911",
		"voice_plan_minutes": 150,
		"voice_overage_rate": 0.35,
	}
	if is_agency_site():
		defaults.update(
			{
				"business_name": "Dezino360",
				"website": "dezino360.com",
				"sender_name": "The Dezino360 team",
				"booking_url": "https://app.dezino360.com/book",  # the Hub's own booking page (cutover step 3)
			}
		)
		# The live Zoho Bookings service, read from its public page (1 Nov 2026).
		defaults.update(
			{
				"booking_title": "15-min Discovery Call",
				"privacy_url": "https://dezino360.com/privacy",
				"booking_logo": LOGO,
				"booking_intro": "A quick 15-minute call to hear about your business and show you how Dezino360 "
				"can bring in and manage your leads. No pressure, no obligation.",
			}
		)
		from dezino360.crm_setup import DEFAULT_FOLLOW_UPS, DEFAULT_INSTANT_REPLY
		from dezino360.voice_facts import AGENCY_FACTS

		defaults["voice_facts"] = AGENCY_FACTS

		for n, text in DEFAULT_FOLLOW_UPS.items():
			defaults.update({f"fu{n}_{part}": value for part, value in text.items()})
		defaults.update({f"ir_{part}": value for part, value in DEFAULT_INSTANT_REPLY.items()})
	for field, value in defaults.items():
		if not frappe.db.get_single_value("Dezino360 Settings", field):
			frappe.db.set_single_value("Dezino360 Settings", field, value)
