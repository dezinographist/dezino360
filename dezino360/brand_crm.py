"""Image-build step: the CRM's own page, app name and icons say Dezino360 (owner, 3 Dec 2026; part B).

Run once in the image build (infra/frappe/Containerfile), after the apps are in place:
    env/bin/python apps/dezino360/dezino360/brand_crm.py
Because it runs in every build, an update of the upstream CRM is branded again automatically; if the upstream files change
so much that a change can't be made, the build FAILS here rather than shipping an unbranded page.

What it changes (screens only; copyright and licence notices in the source files are kept, as the AGPL requires):
  - the CRM page template and its built index: title, home-screen name, icons; the iOS start-up images (upstream art)
    are dropped; our stylesheet and script are added (public/css/dezino360-crm.css, public/js/dezino360-crm.js);
  - the installable-app manifest: name, description, colours, icons;
  - the upstream icon files are replaced by Dezino360's (so any other reference shows ours);
  - the app's display title in the apps screen.
The changed files are part of this public repository (AGPL section 13: the source of what runs is offered).
"""

import json
import re
import shutil
import sys
from pathlib import Path

BENCH = Path(__file__).resolve().parents[3]  # apps/dezino360/dezino360/brand_crm.py -> bench
CRM = BENCH / "apps" / "crm" / "crm"
OURS = BENCH / "apps" / "dezino360" / "dezino360" / "public"
BRAND, PLUM, DEEP = "Dezino360", "#7a004b", "#3d0026"
HEAD_ADD = ('<link rel="stylesheet" href="/assets/dezino360/css/dezino360-crm.css">'
	'<script src="/assets/dezino360/js/dezino360-crm.js"></script>')


def fail(msg):
	print(f"BRAND-CRM FAILED: {msg}")
	sys.exit(1)


def page(path):
	html = path.read_text()
	if "dezino360-crm.js" in html:
		return "already branded"
	n0 = html.count("Frappe CRM")
	html = html.replace("<title>Frappe CRM</title>", f"<title>{BRAND}</title>")
	html = html.replace('content="Frappe CRM"', f'content="{BRAND}"')
	# iOS start-up images: multi-line <link rel="apple-touch-startup-image" ... /> blocks
	html = re.sub(r'\s*<link\s+rel="apple-touch-startup-image"[^>]*?/?>', "", html, flags=re.S)
	html = html.replace("/assets/crm/manifest/apple-icon-180.png", "/assets/dezino360/images/apple-touch-icon.png")
	if "</head>" not in html:
		fail(f"{path}: no </head>")
	html = html.replace("</head>", HEAD_ADD + "</head>", 1)
	if "Frappe CRM" in html:
		fail(f"{path}: 'Frappe CRM' still in the page ({n0} before)")
	path.write_text(html)
	return f"branded ({n0} names replaced)"


def manifest(path):
	m = json.loads(path.read_text())
	m.update(name=BRAND, short_name=BRAND, description=f"{BRAND}: your leads, calls and bookings in one place",
		theme_color=PLUM, background_color="#ffffff")
	m["icons"] = [{"src": f"/assets/dezino360/images/icon-{s}.png", "sizes": f"{s}x{s}", "type": "image/png", "purpose": p}
		for s in (192, 512) for p in ("any", "maskable")]
	path.write_text(json.dumps(m))
	return "branded"


def icons():
	pairs = {"manifest/manifest-icon-192.maskable.png": "images/icon-192.png",
		"manifest/manifest-icon-512.maskable.png": "images/icon-512.png",
		"manifest/apple-icon-180.png": "images/apple-touch-icon.png",
		"frontend/favicon.png": "images/icon-192.png"}
	for theirs, ours in pairs.items():
		if (CRM / "public" / theirs).exists():
			shutil.copyfile(OURS / ours, CRM / "public" / theirs)
	return f"{len(pairs)} icons replaced"


def hooks(path):
	src = path.read_text()
	new = src.replace('app_title = "Frappe CRM"', f'app_title = "{BRAND}"', 1)
	new = re.sub(r'("logo": )"/assets/crm/images/logo\.svg"', r'\1"/assets/dezino360/images/icon-192.png"', new)
	new = new.replace('app_icon_url = "/assets/crm/images/logo.svg"', 'app_icon_url = "/assets/dezino360/images/icon-192.png"')
	if f'app_title = "{BRAND}"' not in new:
		fail(f"{path}: app_title not found")
	path.write_text(new)
	return "app title and icon"


if __name__ == "__main__":
	for label, fn, p in (("crm.html", page, CRM / "www" / "crm.html"), ("index.html", page, CRM / "public" / "frontend" / "index.html"),
			("manifest", manifest, CRM / "public" / "frontend" / "manifest.webmanifest"), ("hooks", hooks, CRM / "hooks.py")):
		if not p.exists():
			fail(f"{p} is missing")
		print(f"brand-crm: {label}: {fn(p)}")
	print(f"brand-crm: {icons()}")
	print("BRAND-CRM OK")
