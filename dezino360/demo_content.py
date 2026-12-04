"""Sample content for DEMO workspaces (owner, 1 Dec 2026): the leads, notes, texts and receptionist facts a
prospect sees in a demo. Every lead is fictional and marked "(Sample)", with an example.com email and a
555-01xx number (the range set aside for fiction). The copy makes no claims about the business: no licences,
response times, prices, guarantees or reviews. Plumbing is written in full; any other industry gets the
neutral version built from the industry's name.
"""

# (first, last, city, source, status, what they need)
PLUMBING_LEADS = [
	("Maria", "Lopez", "Austin, TX", "Website Form", "New", "Kitchen sink drains slowly and the garbage disposal hums but won't turn."),
	("James", "Carter", "Round Rock, TX", "Phone", "New", "Water heater is making a popping noise and the hot water runs out fast."),
	("Priya", "Shah", "Austin, TX", "Chat", "New", "Asked about replacing two old bathroom faucets with new ones she already bought."),
	("Daniel", "Kim", "Pflugerville, TX", "Website Form", "New", "Toilet keeps running after every flush."),
	("Sofia", "Martinez", "Cedar Park, TX", "Website Form", "New", "Low water pressure in the upstairs shower only."),
	("Robert", "Nguyen", "Austin, TX", "Phone", "Contacted", "Small leak under the bathroom vanity; there's a stain on the cabinet floor."),
	("Emily", "Brooks", "Georgetown, TX", "Chat", "Contacted", "Wants a quote to move the laundry hookups to the garage."),
	("Marcus", "Hill", "Austin, TX", "Website Form", "Contacted", "Outdoor hose bib is dripping and won't shut off fully."),
	("Hannah", "Reed", "Leander, TX", "Booking", "Contacted", "Remodeling a bathroom and needs the plumbing roughed in."),
	("Carlos", "Rivera", "Austin, TX", "Phone", "Meeting Booked", "Main drain backs up into the tub when the washer runs."),
	("Grace", "Patel", "Round Rock, TX", "Booking", "Meeting Booked", "Wants to compare tank and tankless water heaters before replacing hers."),
	("Tyler", "Evans", "Austin, TX", "Website Form", "Meeting Booked", "Buying a 1970s house and wants the plumbing looked over."),
	("Olivia", "Chen", "Cedar Park, TX", "Website Form", "Qualified", "Needs a new kitchen sink and faucet installed during a countertop change."),
	("Nathan", "Ward", "Austin, TX", "Phone", "Qualified", "Rental property: two leaking shower valves to replace."),
	("Ashley", "Moore", "Kyle, TX", "Chat", "Unqualified", "Was looking for a pool repair company, not a plumber."),
]

PLUMBING_NOTES = {
	"Robert": "Called back, no answer. Left a voicemail and sent the booking link.",
	"Emily": "Spoke on the phone. Wants a rough price range first; will book a visit after.",
	"Carlos": "Booked through the receptionist. Asked about access to the cleanout outside.",
	"Olivia": "Countertop install is on the 14th; sink and faucet must be in the same week.",
	"Nathan": "Landlord. Tenants are home weekdays after 3pm.",
	"Ashley": "Not a fit: pool equipment. Pointed her to a pool service company.",
}

GENERIC_NEEDS = [
	"Asked for a quote on a {i} job at home.",
	"Wants to know the next available time for a {i} visit.",
	"Has a small {i} problem and wants advice on whether it needs a visit.",
	"Comparing a few {i} companies for a project next month.",
	"Asked what information we need to give a {i} estimate.",
	"Needs {i} work at a rental property.",
	"Asked about a follow-up visit for earlier {i} work.",
	"Wants a {i} estimate before buying a house.",
	"Called after hours about a {i} question.",
	"Planning a remodel and needs {i} work as part of it.",
	"Asked whether we work in their area.",
	"Wants to book a {i} visit for a weekday morning.",
	"Asked about a {i} maintenance visit.",
	"Needs {i} work done before a move-in date.",
	"Was looking for a different kind of company.",
]

GENERIC_NOTES = {
	"Robert": "Called back, no answer. Left a voicemail and sent the booking link.",
	"Emily": "Spoke on the phone. Wants a rough price range first.",
	"Carlos": "Booked through the receptionist.",
	"Olivia": "Ready to go ahead once the date is confirmed.",
	"Nathan": "Landlord. Tenants are home weekdays after 3pm.",
	"Ashley": "Not a fit for this business.",
}


def leads(industry):
	if (industry or "").strip().lower() == "plumbing":
		return PLUMBING_LEADS, PLUMBING_NOTES
	i = (industry or "service").strip().lower()
	rows = [(f, l, c, src, st, GENERIC_NEEDS[n].format(i=i)) for n, (f, l, c, src, st, _x) in enumerate(PLUMBING_LEADS)]
	return rows, GENERIC_NOTES


def job_words(industry):
	"""'your plumbing job' / 'your roofing job'."""
	i = (industry or "").strip().lower()
	return f"your {i} job" if i else "your job"


def texts(business, industry):
	"""Instant reply and the three follow-ups. Plain, no claims; the button opens the booking page."""
	job = job_words(industry)
	return {
		"ir_subject": f"Thanks for contacting {business}",
		"ir_body": f"<p>Thanks for getting in touch with {business}. We have your message about {job} and someone from "
		"our team will get back to you as soon as we can.</p><p>Want to talk sooner? Pick a time for a short call:</p>",
		"ir_button": "Pick a time for a call",
		"ir_after_button": "<p>No time that works? Just reply to this email.</p>",
		"fu1_subject": f"Still need help with {job}?",
		"fu1_body": f"<p>You got in touch with {business} a few days ago and we haven't spoken yet.</p>"
		"<p>If it's still on your list, pick a time for a short call and we'll talk it through.</p>",
		"fu1_button": "Pick a time",
		"fu2_subject": f"A quick question about {job}",
		"fu2_body": "<p>To give you a clear answer, it helps to know three things: what's happening, where it is, and "
		"when you'd like it done.</p><p>Reply to this email with those, or book a short call.</p>",
		"fu2_button": "Book a short call",
		"fu3_subject": "Should we close your inquiry?",
		"fu3_body": "<p>This is our last note about your inquiry. We don't want to fill your inbox.</p>"
		"<p>If the job is still on your list, the quickest next step is a short call. If the timing is wrong, no "
		"problem.</p>",
		"fu3_button": "Book a short call",
	}


def booking(business, industry):
	i = (industry or "").strip().lower()
	return {
		"booking_title": "15-minute call",
		"booking_intro": f"A short call with {business} about {job_words(industry)}. Pick a time that suits you.",
	}


def voice_facts(business, industry):
	"""What the demo receptionist may say. A sample business: nothing about prices, licences or guarantees."""
	i = (industry or "service").strip().lower()
	return (
		f"This is {business}, a SAMPLE {i} business used to demonstrate the Dezino360 AI receptionist.\n"
		f"- Services: {i} work for homes and small businesses.\n"
		"- Service area: the local area; for anything else, take the caller's details and the team will confirm.\n"
		"- Prices: never give prices. Offer a short call or a visit to quote.\n"
		"- Booking: offer a 15-minute call from the free times.\n"
		"- If asked, say this is a demonstration line."
	)


# ---- Industrial burners, B2B (the Flamco Combustions demo; owner, 3 Dec 2026) ---------------------------------------
# Products and places from flamcoburners.com (read 3 Dec 2026): light and heavy oil burners, gas burners, a gas burner
# control box, oil (fuel) pumps, spare parts (ignition electrodes, gas regulators), baby steam boilers; office New Delhi
# (West Patel Nagar), factory Sonepat (Barhi Industrial Estate), Haryana. Every enquiry below is fictional and marked
# "(Sample)", with an example.com email and a clearly fake number (+91 00000 …). Deal values are SAMPLE figures in INR
# for the business's own sales, not Dezino360 prices (none are shown in this demo; guardrail 3).

# (first, last, city, source, status, need, company)
BURNER_LEADS = [
	("Rakesh", "Gupta", "Panipat, Haryana", "Website Form", "New", "Quotation for a heavy oil burner for a 2-ton boiler at our dyeing unit.", "Gupta Dyeing Works"),
	("Sunil", "Mehta", "Kundli, Haryana", "Phone", "New", "Needs spare nozzles and ignition electrodes for an existing light oil burner.", "Mehta Food Products"),
	("Anita", "Sharma", "Baddi, Himachal Pradesh", "Website Form", "New", "Asked for a gas burner control box for a new PNG line.", "Sharma Pharma Pvt Ltd"),
	("Vikram", "Singh", "Karnal, Haryana", "Chat", "New", "Wants a quotation for a baby steam boiler for rice parboiling.", "Singh Rice Mills"),
	("Pooja", "Verma", "Ludhiana, Punjab", "Website Form", "New", "Oil pump is leaking; needs a replacement pump and fitting advice.", "Verma Textiles"),
	("Arjun", "Malhotra", "Okhla, New Delhi", "Phone", "Contacted", "Comparing light oil burners for two bakery ovens.", "Malhotra Bakery Equipment"),
	("Neha", "Kapoor", "Bahadurgarh, Haryana", "Website Form", "Contacted", "Asked about converting a burner from HSD to natural gas.", "Kapoor Chemicals"),
	("Mohit", "Jain", "Muzaffarnagar, Uttar Pradesh", "Phone", "Meeting Booked", "Booked a call about a heavy oil burner overhaul.", "Jain Paper Mills"),
	("Ritu", "Agarwal", "Faridabad, Haryana", "Booking", "Meeting Booked", "Booked a call to discuss a burner for a zinc kettle.", "Agarwal Galvanizers"),
	("Deepak", "Yadav", "Gurugram, Haryana", "Website Form", "Meeting Booked", "Wants to discuss an annual spare-parts supply.", "Yadav Engineering Works"),
	("Kavita", "Joshi", "Dehradun, Uttarakhand", "Phone", "Qualified", "Accepted the quotation for a gas burner for the laundry boiler.", "Joshi Hotels and Resorts"),
	("Sanjay", "Bansal", "Sonepat, Haryana", "Website Form", "Qualified", "Ready to order two light oil burners with control panels.", "Bansal Rubber Industries"),
	("Meera", "Iyer", "Noida, Uttar Pradesh", "Chat", "Contacted", "Asked about delivery time for an oil pump and spares.", "Iyer Packaging"),
	("Harish", "Saini", "Rohtak, Haryana", "Phone", "Contacted", "Needs a burner service visit before winter.", "Saini Dairy"),
	("Farhan", "Qureshi", "Ghaziabad, Uttar Pradesh", "Website Form", "Unqualified", "Was looking for induction furnace parts, not burners.", "Qureshi Foundry"),
]
BURNER_NOTES = {
	"Arjun": "Sent the light oil burner brochure. Follow up on oven sizes.",
	"Neha": "Needs the gas pressure details from their PNG supplier first.",
	"Mohit": "Booked through the website. Burner is about 12 years old.",
	"Kavita": "Quotation accepted. Waiting for the purchase order.",
	"Sanjay": "Wants delivery to the Sonepat site within three weeks.",
	"Farhan": "Not a fit: induction furnaces. Thanked him and closed.",
}
BURNER_DEAL_VALUES = {"Kavita": 385000, "Sanjay": 240000}  # SAMPLE INR values for the two Qualified enquiries


def is_burners(industry):
	return "burner" in (industry or "").lower()


def locale(industry):
	"""Country details for a demo's sample leads and settings."""
	if is_burners(industry):
		return {"phone": "+91 00000 0{:04d}", "market": "India", "voice_language": "English (India)", "emergency": "112",
			"currency": "INR", "deal_values": BURNER_DEAL_VALUES}
	return {"phone": "+1 555 010 {:04d}", "market": "North America", "voice_language": "English (US)", "emergency": "911",
		"currency": None, "deal_values": {}}


def burner_texts(business):
	"""English (Indian spelling: enquiry) and Hindi texts. Hindi follows the approved rules (owner, 3 Dec 2026)."""
	return {
		"ir_subject": f"Thanks for your enquiry to {business}",
		"ir_body": f"<p>Thanks for contacting {business}. We have your enquiry and our sales team will get back to you "
		"shortly.</p><p>Want to talk sooner? Pick a time for a short call:</p>",
		"ir_button": "Pick a time for a call",
		"ir_after_button": "<p>No time that works? Just reply to this email.</p>",
		"fu1_subject": "Still looking into your burner requirement?",
		"fu1_body": f"<p>You contacted {business} a few days ago and we haven't spoken yet.</p>"
		"<p>If the requirement is still open, pick a time for a short call and our team will take you through it.</p>",
		"fu1_button": "Pick a time",
		"fu2_subject": "A quick question about your requirement",
		"fu2_body": "<p>To prepare a quotation it helps to know the fuel, the boiler or furnace size, and when you need "
		"it.</p><p>Reply to this email with those, or book a short call.</p>",
		"fu2_button": "Book a short call",
		"fu3_subject": "Should we close your enquiry?",
		"fu3_body": "<p>This is our last note about your enquiry. If it's still open, the quickest next step is a short "
		"call.</p>",
		"fu3_button": "Book a short call",
		"ir_subject_hi": f"{business} से संपर्क करने के लिए धन्यवाद",
		"ir_body_hi": f"<p>{business} से संपर्क करने के लिए धन्यवाद। हमें आपकी पूछताछ मिल गई है और हमारी सेल्स टीम जल्द ही "
		"आपसे संपर्क करेगी।</p><p>जल्दी बात करनी हो तो एक छोटी कॉल के लिए समय चुनें:</p>",
		"ir_button_hi": "कॉल का समय चुनें",
		"ir_after_button_hi": "<p>कोई समय ठीक नहीं है? बस इस ईमेल का जवाब दें।</p>",
		"booking_title_hi": "15 मिनट की कॉल",
	}


def burner_booking(business):
	return {"booking_title": "15-minute call", "booking_intro": f"A short call with {business} about your burner, boiler or "
		"spare-parts requirement. Pick a time that suits you."}


def burner_facts(business):
	"""What the receptionist may say: only facts from the business's own website (read 3 Dec 2026). No prices."""
	return (
		f"This is {business}. This line is a DEMONSTRATION set up for {business}; say so if asked.\n"
		"PRODUCTS (from the company's website)\n"
		"- Light oil burners and heavy oil burners.\n"
		"- Gas burners, and a gas burner control box.\n"
		"- Oil (fuel) pumps and spare parts such as ignition electrodes and gas regulators.\n"
		"- Baby steam boilers.\n"
		"LOCATIONS\n"
		"- Office: West Patel Nagar, New Delhi.\n"
		"- Factory: Barhi Industrial Estate, Sonepat, Haryana.\n"
		"PRICES AND QUOTATIONS\n"
		"- Never give prices or delivery times. Take the requirement (fuel, boiler or furnace size, quantity, city) and "
		"offer a quotation from the sales team, or a 15-minute call.\n"
		"BOOKING\n"
		"- Offer a 15-minute call from the free times."
	)
