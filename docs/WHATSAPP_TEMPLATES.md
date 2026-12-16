# WhatsApp message templates for Meta

Submit these in WhatsApp Manager → Message templates → Create template. Each name is created once,
with one language version per language (`bn` and `en`). Text is copied exactly; Meta compares the
body when it reviews and again on every send. Nothing here gives medical advice, names a medicine,
or tells anyone to take a dose now or late (AGENTS.md: Sathi, and `tests/test_stage_f.py`).

Cost: one utility template to a Bangladeshi number is about $0.004 ([COSTS.md](COSTS.md)).
Every template here is off until Meta approves it and the setting is on.

## 1. `oushodh_missed_dose`

Sent by `backend/app/missed.py` (`_whatsapp`) when a medicine time was not marked as taken and the
family turned WhatsApp alerts on. The code sends the name from `WHATSAPP_MISSED_TEMPLATE` (default
`oushodh_missed_dose`), language `bn`, and exactly one body parameter: the time of day.

- **Category:** Utility
- **Name:** `oushodh_missed_dose`
- **Header:** none
- **Buttons:** none

### Language: Bangla (`bn`), the one the code sends

Body:

<!-- body:oushodh_missed_dose:bn -->
```text
ওষুধসাথী: {{1}} ওষুধ এখনো 'খেয়েছি' চিহ্ন পায়নি। প্রশ্ন থাকলে ফার্মাসিস্টকে জিজ্ঞেস করুন।
OushodhSathi: a medicine has not been marked as taken. Questions? Ask the pharmacist.
```

| Variable | What it is | Example for Meta |
| --- | --- | --- |
| `{{1}}` | the time of day, in Bangla (`SLOT_BN` in `missed.py`): সকালের, দুপুরের or রাতের | `সকালের` |

Footer: `ওষুধসাথী · OushodhSathi`

### Language: English (`en`)

Body:

<!-- body:oushodh_missed_dose:en -->
```text
OushodhSathi: the {{1}} medicine has not been marked as taken yet. Questions? Ask the pharmacist.
```

| Variable | What it is | Example for Meta |
| --- | --- | --- |
| `{{1}}` | the time of day: morning, midday or evening | `morning` |

Footer: `OushodhSathi`

The code sends only the `bn` version today. The Bangla body already carries an English line, so
every family reads both. The `en` version is there for an English-only number later, and is
approved now so it is ready.

## 2. `oushodh_emergency_alert`

For the family contact when someone reports an emergency on a check-in call, on WhatsApp or to
Sathi. **The code does not send this template yet.** Emergency alerts go out at once through the
n8n webhook (`_notify_emergency` in `backend/app/main.py`) and never wait for email. Approve it
now, so WhatsApp can be added as a channel without another wait for review.

The wording is the fixed emergency message from `backend/app/guard.py` (`EMERGENCY_BN`,
`EMERGENCY_EN`; AGENTS.md: "Emergency words get a fixed message and a Call 999 button. No AI is
involved."). It sends people to help. It is not medical advice and says nothing about doses.

- **Category:** Utility
- **Name:** `oushodh_emergency_alert`
- **Header:** none
- **Buttons:** none. A call button needs a full international number, and 999 is a short code, so
  the number stays in the text.

### Language: Bangla (`bn`)

Body:

<!-- body:oushodh_emergency_alert:bn -->
```text
ওষুধসাথী: {{1}} জরুরি সমস্যার কথা জানানো হয়েছে। এটা জরুরি হতে পারে। এখনই কাছের হাসপাতালে যান বা ৯৯৯-এ কল করুন।
```

| Variable | What it is | Example for Meta |
| --- | --- | --- |
| `{{1}}` | where it was reported, in Bangla: আজকের চেক-ইন কলে, WhatsApp-এ or অ্যাপে | `আজকের চেক-ইন কলে` |

Footer: `ওষুধসাথী · OushodhSathi`

### Language: English (`en`)

Body:

<!-- body:oushodh_emergency_alert:en -->
```text
OushodhSathi: an emergency was reported {{1}}. This may be an emergency. Go to the nearest hospital now or call 999.
```

| Variable | What it is | Example for Meta |
| --- | --- | --- |
| `{{1}}` | where it was reported: on today's check-in call, on WhatsApp or in the app | `on today's check-in call` |

Footer: `OushodhSathi`

## What never goes in a template

No patient names, phone numbers, medicine names, doses or adherence figures. The only variable is
a time of day or a channel. Meta stores template sends, so that is all it sees.

## After approval

1. Render → the API service → Environment: `WHATSAPP_MISSED_TEMPLATE=oushodh_missed_dose`.
2. Families turn WhatsApp alerts on in their settings. Sends stop at 300 a month in all
   (`WHATSAPP_MONTHLY_CAP` in `missed.py`).

`backend/tests/test_whatsapp_templates.py` checks that this file and the code agree on each
template's name, language and number of variables.
