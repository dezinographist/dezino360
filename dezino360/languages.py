"""Languages per workspace (docs/LANGUAGES-PLAN.md; owner's approval to build, 2 Dec 2026).

A workspace picks its receptionist's languages (Dezino360 Settings → AI receptionist → Languages; owner, 3 Dec 2026):
- "English only" (the default): as before.
- "Hindi only": the welcome is in Hindi only; the receptionist still understands and answers English or Hinglish if the
  caller switches; every email (instant reply, booking confirmation, reminders) goes in Hindi.
- "English + Hindi": the English welcome, then one short Hindi line; the receptionist answers in the caller's language;
  emails go in the lead's own language (English if it isn't known).
Each lead has a Language (from the call, the website form or the booking page link ?lang=hi). Spanish is PARKED: its code
and DRAFT words stay, but it isn't offered.

Copy gate (gate 7): Hindi is APPROVED (the owner, the Hindi checker, 3 Dec 2026). A language not in APPROVED (Spanish) is
used only where the site config has "dezino360_draft_languages": 1. Approving a language = adding it to APPROVED in a
release, after its checker's written OK. No India price or offer comes with Hindi (guardrail 3): it's a language setting.
"""

import re

import frappe
from frappe.utils import cint, flt

NAMES = {"en": "English", "es": "Spanish", "hi": "Hindi"}
CODES = {v: k for k, v in NAMES.items()}
# The call's languages, its FIRST language first (the welcome's language, and the voice the call starts in).
PAIRS = {"English only": ["en"], "Hindi only": ["hi", "en"], "English + Hindi": ["en", "hi"], "English + Spanish": ["en", "es"]}
# Offered in Settings (owner, 3 Dec 2026). Spanish is PARKED: a stored "English + Spanish" counts as English only.
OFFERED = ("English only", "Hindi only", "English + Hindi")
APPROVED = {"en", "hi"}  # Hindi: approved by the owner (the Hindi checker), 3 Dec 2026. Spanish: parked, DRAFT.

# Daisy's voices (owner, 3 Dec 2026: Deepgram only; one female persona; the top pair of the voice test, same pitch and
# pace): English Flux Bree at 1.0, Hindi Flux Sunita at 1.1. Every workspace may set its own (Settings), within these forms.
DEFAULT_VOICES = {"en": ("flux-bree-en", 1.0), "hi": ("flux-sunita-hi", 1.1), "es": ("aura-2-estrella-es", None)}
VOICE_FORM = {"en": re.compile(r"^(aura-2|flux)-[a-z]+-en$"), "hi": re.compile(r"^flux-[a-z]+-hi$"),
	"es": re.compile(r"^aura-2-[a-z]+-es$")}
SPEED_RANGE = (0.7, 1.5)
# Daisy's name in Hindi lines (owner, 3 Dec 2026): डेज़ी. A workspace with another agent name sets its own Hindi spelling.
DEFAULT_NAME_HI = {"Daisy": "डेज़ी"}

# Babel date patterns. English keeps the Hub's existing wording exactly (strftime in booking.py).
DATE_LONG = {"es": "EEEE d 'de' MMMM 'de' y, h:mm a", "hi": "EEEE, d MMMM y, h:mm a"}
DATE_SHORT = {"es": "EEE d 'de' MMM, h:mm a", "hi": "EEE, d MMM, h:mm a"}

# The words around each email (the workspace's own text goes in between). English = the approved wording in use today.
# hi: APPROVED by the owner, 3 Dec 2026 (polite "आप"; "आपकी कॉल"; reminder subject "रिमाइंडर:").
# es: DRAFT, parked (US Spanish, formal "usted"). The call's name ({0}) can be any word, so no sentence depends on its gender.
WORDS = {
	"en": {
		"hello_named": "Hi {0},", "hello": "Hi there,", "regards": "Kind regards,",
		"footer_inquiry": "You are receiving this because you sent an inquiry through {0}.",
		"booked": "Your {0} is booked for <strong>{1}</strong> ({2} time).",
		"reminder": "A reminder: your {0} is {1}, at <strong>{2}</strong> ({3} time).",
		"join": "Join the video call", "change": "Need a different time? Reply to this email.",
		"subject_booked": "Booked: {0}, {1}", "subject_reminder": "Reminder: {0}, {1}",
		"in_1h": "in 1 hour", "today": "today", "tomorrow": "tomorrow", "ics_summary": "{0} with {1}",
	},
	"es": {  # DRAFT
		"hello_named": "Hola, {0}:", "hello": "Hola:", "regards": "Saludos cordiales,",
		"footer_inquiry": "Recibe este correo porque envió una consulta a través de {0}.",
		"booked": "Reservamos su {0} para el <strong>{1}</strong> (hora de {2}).",
		"reminder": "Le recordamos que su {0} es {1}, el <strong>{2}</strong> (hora de {3}).",
		"join": "Unirse a la videollamada", "change": "¿Necesita otro horario? Responda a este correo.",
		"subject_booked": "Reserva confirmada: {0}, {1}", "subject_reminder": "Recordatorio: {0}, {1}",
		"in_1h": "en 1 hora", "today": "hoy", "tomorrow": "mañana", "ics_summary": "{0} con {1}",
	},
	"hi": {  # APPROVED (owner, 3 Dec 2026)
		"hello_named": "नमस्ते {0},", "hello": "नमस्ते,", "regards": "सादर,",
		"footer_inquiry": "आपको यह ईमेल इसलिए मिला है क्योंकि आपने {0} के ज़रिए पूछताछ भेजी थी।",
		"booked": "आपकी कॉल ({0}) <strong>{1}</strong> ({2} समय) के लिए बुक हो गई है।",
		# "आपकी कॉल" (owner, 2 Dec 2026): the call is always "कॉल" (feminine); the workspace's call name follows in brackets.
		"reminder": "याद दिला दें: आपकी कॉल ({0}) {1} है, <strong>{2}</strong> ({3} समय) पर।",
		"join": "वीडियो कॉल से जुड़ें", "change": "कोई और समय चाहिए? इस ईमेल का जवाब दें।",
		"subject_booked": "बुकिंग पक्की: {0}, {1}", "subject_reminder": "रिमाइंडर: {0}, {1}",
		"in_1h": "1 घंटे में", "today": "आज", "tomorrow": "कल", "ics_summary": "{1} के साथ {0}",
	},
}

# Settings fields with each language's own copy of the workspace's texts (blank = the English one is used).
IR_FIELDS = ("ir_subject", "ir_body", "ir_button", "ir_after_button")


def drafts_allowed():
	return bool(cint(frappe.conf.get("dezino360_draft_languages")))


def usable(code):
	"""May this workspace use this language with real people? Approved ones always; drafts only where allowed."""
	return code in APPROVED or (code in NAMES and drafts_allowed())


def workspace_languages(s):
	"""The workspace's languages, first language first, without any it may not use yet."""
	choice = (s.get("voice_languages") or "").strip()
	return [c for c in PAIRS.get(choice if choice in OFFERED else "English only", ["en"]) if usable(c)] or ["en"]


def code_of(value):
	"""'es', 'Spanish', 'es-MX', 'spanish' -> 'es'; anything else -> None."""
	v = (value or "").strip()
	if not v:
		return None
	if v in CODES:
		return CODES[v]
	v = v.lower().replace("_", "-").split("-")[0]
	return v if v in NAMES else {n.lower(): c for c, n in NAMES.items()}.get(v)


def name_of(value):
	"""The lead's Language field value for a code or name, or None."""
	c = code_of(value)
	return NAMES.get(c) if c else None


def email_language(s, value):
	"""The language an email to this lead goes in. A workspace whose first language isn't English ("Hindi only"): always
	that language. Otherwise the lead's own language if the workspace has it, else English."""
	langs = workspace_languages(s)
	if langs[0] != "en":
		return langs[0]
	c = code_of(value)
	return c if c and c in langs else "en"


def words(code):
	return WORDS.get(code) or WORDS["en"]


def hello(code, first_name):
	w = words(code)
	return w["hello_named"].format(first_name) if (first_name or "").strip() else w["hello"]


def when(local, code, short=False):
	"""A local date and time in the email's language. English: the Hub's existing wording."""
	if code == "en" or code not in DATE_LONG:
		return local.strftime("%a %-d %b, %-I:%M %p" if short else "%A %-d %B %Y, %-I:%M %p")
	from babel.dates import format_datetime

	return format_datetime(local, (DATE_SHORT if short else DATE_LONG)[code], locale=code)


def booking_title(s, code):
	"""The call's name in this language (Settings: booking_title_es / _hi), else the workspace's own."""
	return ((s.get(f"booking_title_{code}") or "").strip() if code != "en" else "") or s.booking_title


def instant_reply_texts(s, code):
	"""(subject, body, button, after_button) in this language, or None when the workspace hasn't written them all (or a
	text still says DRAFT): the English ones are used then."""
	if code == "en":
		return None
	texts = [s.get(f"{f}_{code}") or "" for f in IR_FIELDS]
	if not all(t.strip() for t in texts[:3]) or any("DRAFT" in t for t in texts):
		return None
	return tuple(texts)


def voice(s, code):
	"""(model, speed) for one language: the workspace's own (Settings) when it is a valid Deepgram voice for that language
	and a speed in range, else the default."""
	model, speed = DEFAULT_VOICES[code]
	own = (s.get(f"voice_voice_{code}") or "").strip().lower()
	if own and VOICE_FORM[code].match(own):
		model = own
	own_speed = flt(s.get(f"voice_speed_{code}")) if s.get(f"voice_speed_{code}") not in (None, "") else None
	if own_speed and SPEED_RANGE[0] <= own_speed <= SPEED_RANGE[1]:
		speed = own_speed
	return model, speed


def voices(s, codes):
	"""{"en": {"model": ..., "speed": ...}, ...} for the call's languages (English always included)."""
	return {c: dict(zip(("model", "speed"), voice(s, c))) for c in dict.fromkeys(["en", *codes]) if c in DEFAULT_VOICES}


def agent_name_hi(s):
	"""The agent's name as Hindi lines write it: the workspace's own, else डेज़ी for Daisy, else the name as it is."""
	name = (s.get("voice_agent_name") or "").strip() or "Daisy"
	return (s.get("voice_agent_name_hi") or "").strip() or DEFAULT_NAME_HI.get(name, name)


# ---- email pieces (Spanish / Hindi; English emails keep their own templates, unchanged) -------------------------------


def esc(value):
	return frappe.utils.escape_html(value or "")


def lead_language(value, current=None):
	"""The Language field value to store: a known language, else whatever is already there (a lead keeps its language)."""
	return (current or "").strip() or name_of(value) or ""


def booking_email_args(code, s, booking, local, soon=None):
	"""The words for a booking confirmation (soon=None) or reminder in Spanish or Hindi, escaped for the template."""
	w = words(code)
	title, tz = esc(booking_title(s, code)), esc(booking.visitor_time_zone or "UTC")
	when_long = esc(when(local, code))
	line = w["reminder"].format(title, esc(soon), when_long, tz) if soon else w["booked"].format(title, when_long, tz)
	return {
		"lang": code,
		"hello": esc_hello(code, (booking.full_name or "").split(" ")[0]),
		"line": line,
		"join": esc(w["join"]),
		"change": esc(w["change"]),
		"regards": esc(w["regards"]),
	}


def esc_hello(code, first_name):
	w = words(code)
	return w["hello_named"].format(esc(first_name)) if (first_name or "").strip() else esc(w["hello"])
