"""The junk-call rule for the AI receptionist (owner, 1 Dec 2026): the Worker's rule of 17 Nov 2026 (src/junk.js),
word for word, so the website's phone line and the Hub class a call the same way. No Frappe import: the Mac test
(infra/frappe/tests/junk_rule_test.py) runs it against the real call summaries of Nov 2026.

A call is junk when the caller gave no email AND the summary describes a robocall: an automated or spam
message/recording/call, a robocall, a prerecorded or recorded message, or a caller who did not speak.
Phrases, not single words: Dezino360 sells automation and AI receptionists, so a real prospect's summary can say
"asked about automated follow-ups" or "call recordings".
"""

import re

JUNK_PHRASES = re.compile(
	"|".join(
		[
			r"\brobo-?calls?\b",
			r"\bautomated (spam |robo-?call |pre-?recorded )?(message|recording|call|caller|voice|solicitation|prompt|phone tree|menu)s?\b",
			r"\bspam (message|recording|call|solicitation)s?\b",
			r"\bpre-?recorded\b",
			r"\brecorded (message|voice|solicitation)\b",
			r"\b(did ?n[o']t|never) (speak|say anything|state a request)\b",
			r"\bno (speech|one spoke|response from the caller)\b",
		]
	),
	re.I,
)


def is_junk_call(summary, email):
	if email:
		return False
	return bool(JUNK_PHRASES.search(str(summary or "")))
