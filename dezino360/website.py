"""Website page details shared by every Dezino360 site."""

import frappe

# The public source of the dezino360 app (published 7 Nov 2026, AGPL-3.0-or-later).
SOURCE_URL = "https://github.com/dezinographist/dezino360"


def update_website_context(context):
	out = {}
	# Frappe's login page is titled just "Login"; the browser tab and bookmarks say whose it is.
	if context.get("path") == "login":
		out["title"] = "Login | Dezino360"
	# The "Dezino360 source code" link in the footer of the login page and every other Hub web page, on every workspace
	# (owner, 3 Dec 2026; AGPL section 13: users are offered the source of what runs). Also on /about-dezino360.
	out["d360_source_url"] = SOURCE_URL
	return out or None
