// Dezino360 brand on the CRM screens (owner, 3 Dec 2026): no upstream product or tool names on screen, no links to
// upstream docs, help or sign-up pages, no "Getting started" panel. Loaded by the CRM page (patched in at image build:
// infra/frappe/brand-crm.py). Text only: it renames or hides what is shown, never data. Copyright and licence notices
// stay in the source code and on the About page (/about-dezino360), as the AGPL requires.
(() => {
	const BRAND = "Dezino360";
	const RENAME = [[/Frappe CRM/g, BRAND]];
	// Menu items, buttons and tabs hidden by their visible label (exact match).
	const HIDE_LABELS = new Set(["Login to Frappe Cloud", "Getting started", "Help center", "Help", "Apps", "ERPNext",
		"Frappe Mail", "Connect ERPNext to Dezino360", "Connect ERPNext to Frappe CRM"]);
	const HIDE_LINKS = /(^|\.)(frappe\.io|frappecloud\.com|frappemail\.com|frappeframework\.com|erpnext\.com)$/i;

	function rename(node) {
		let t = node.nodeValue;
		if (!t || t.indexOf("Frappe") < 0) return;
		for (const [from, to] of RENAME) t = t.replace(from, to);
		if (t !== node.nodeValue) node.nodeValue = t;
	}

	function hideIfLabelled(el) {
		const label = (el.getAttribute("aria-label") || el.textContent || "").trim();
		if (!HIDE_LABELS.has(label)) return false;
		// the clickable item (menu entry, sidebar button or tab), not a whole panel around it
		const item = el.closest('[role="menuitem"], button, a, [role="tab"], li') || el;
		item.style.setProperty("display", "none", "important");
		return true;
	}

	// The upstream onboarding: its side panel ("Getting started", "Welcome to ...", "Help centre") and the sidebar card
	// ("Getting started", "Start now"). Found by their own text (they have no stable ids); the whole panel or card goes.
	const ONBOARDING = new Set(["Getting started", "Help centre", "Help center", "Start now"]);
	const hide = (el) => el && el.style.setProperty("display", "none", "important");
	function hideOnboarding(root) {
		const els = root.matches && root.matches("div, span") ? [root, ...root.querySelectorAll("div, span")] : root.querySelectorAll("div, span");
		for (const el of els) {
			if (el.childElementCount) continue;
			const t = (el.textContent || "").trim();
			if (!ONBOARDING.has(t) && !/^Welcome to /.test(t)) continue;
			const panel = el.closest("div.fixed");
			if (panel && panel.id !== "app") { hide(panel); continue; }
			hide(el.closest("div.shadow-sm"));
		}
	}

	function sweep(root) {
		if (!root || root.nodeType !== 1) return;
		hideOnboarding(root);
		const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
		for (let n = walker.nextNode(); n; n = walker.nextNode()) rename(n);
		root.querySelectorAll('button, a, [role="menuitem"], [role="tab"], [aria-label]').forEach(hideIfLabelled);
		root.querySelectorAll("a[href]").forEach((a) => {
			try {
				if (HIDE_LINKS.test(new URL(a.href, location.href).hostname)) a.style.setProperty("display", "none", "important");
			} catch (e) {}
		});
		if (document.title.indexOf("Frappe") >= 0) document.title = document.title.replace(/Frappe CRM/g, BRAND);
	}

	const start = () => {
		sweep(document.body);
		new MutationObserver((changes) => {
			for (const c of changes) {
				if (c.type === "characterData") rename(c.target);
				c.addedNodes && c.addedNodes.forEach((n) => (n.nodeType === 3 ? rename(n) : sweep(n)));
			}
			if (document.title.indexOf("Frappe") >= 0) document.title = document.title.replace(/Frappe CRM/g, BRAND);
		}).observe(document.documentElement, { childList: true, subtree: true, characterData: true });
	};
	document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", start) : start();
	// Upstream docs and support pages opened by script, not by a link
	const open = window.open;
	window.open = function (url, ...rest) {
		try {
			if (url && HIDE_LINKS.test(new URL(url, location.href).hostname)) return null;
		} catch (e) {}
		return open.call(window, url, ...rest);
	};
})();
