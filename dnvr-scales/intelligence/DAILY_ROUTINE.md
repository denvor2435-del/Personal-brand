# Daily routine: when owners watch, and what they're thinking

> **Everything here is a hypothesis** until `analytics/insights.json` has enough posts to show when *owners* (not just viewers) engage. The one external data point is old: a 2013 contractor survey found Facebook use happens mostly **early morning (35%) and evening (56%)**, off-hours **[source: fb_offhours]**. Treat it as direction, not proof.
> Times below are the **owner's local time**. A post lands at a different local hour in each US zone (table at the bottom).

| Stage | Local time | Where they are | Mindset | Pain points that land | Formats that fit | Length |
|---|---|---|---|---|---|---|
| **Early morning** | 5:00–6:30 | Kitchen, coffee, truck warming up | Planning the day; schedule and money worries before the noise starts | Feast-or-famine, seasonal cash gap, empty schedule, hiring | Uncomfortable truth, straight-talk | 20–30s |
| **Before work** | 6:30–8:00 | Loading trucks, dispatching | Busy, reactive; scrolling only at red lights | none (low attention) | Skip, or a 15–20s hook-only video | 15–20s |
| **Mid-morning** | 8:00–11:30 | On the job | Hands full; phone ringing; can't watch | They're *living* missed calls but won't watch now | Not a priority slot | — |
| **Lunch break** | 11:30–1:00 | In the truck, eating | Most open daytime window; curious; will watch a full video | Missed calls ("did you check your phone this morning?"), price shoppers, quotes | Demonstration, financial breakdown, storytelling | 30–45s |
| **Afternoon** | 1:00–4:30 | Jobs, estimates | Tired, reactive | Estimates wasted, quotes | Short hooks | 20–30s |
| **After work** | 4:30–6:30 | Driving home, returning calls | Frustrated by callbacks and admin still to do | Slow callbacks, voicemails, quotes no follow-up, admin at night | Storytelling, uncomfortable truth | 25–40s |
| **Evening** | 6:30–9:00 | Couch, family, phone in hand | Most relaxed scrolling; also guilt about family time | Owner dependence, no time for family, agency distrust, reactivation | Storytelling, humour, objection-handling, BOFU | 30–45s |
| **Before bed** | 9:00–11:00 | Bed, phone | Reflective; worries return: money, next month, "is this sustainable?" | Seasonal cash gap, burnout, word-of-mouth ceiling; BOFU DMs | Uncomfortable truth, direct-response (DM CTA) | 25–40s |

## How this maps to the 8 daily posts (hypothesis)
Current publish times in `config/brand.json` are ET: 07:00, 09:00, 11:00, 12:30, 15:00, 17:00, 19:00, 21:00. Suggested fit (not yet applied to config, so OPS schedules stay as they are):
| ET slot | Hits (ET / CT / MT / PT) | Best use |
|---|---|---|
| 07:00 | early morning / early / pre-dawn / overnight | TOFU uncomfortable truth (cash, schedule) |
| 09:00 | on the job / before work | weakest slot: TOFU short hook |
| 11:00 | lunch approaching / mid-morning | TOFU missed-call or demo |
| 12:30 | lunch / lunch / mid-morning / early | MOFU demonstration or financial breakdown |
| 15:00 | afternoon | TOFU short |
| 17:00 | after work / after work / afternoon / lunch | MOFU quotes, callbacks |
| 19:00 | evening / after work / after work / afternoon | TOFU storytelling or humour |
| 21:00 | before bed / evening / evening / after work | BOFU (DM CTA) |

## Time zones and the founder (UK)
In winter, ET = UK − 5h, CT = UK − 6h, MT = UK − 7h, PT = UK − 8h (DST shifts these in March; the system uses zoneinfo, never fixed offsets). ET 21:00 is **02:00 UK** and ET 19:00 is **00:00 UK**. The founder publishes manually, so late slots should be **scheduled in each app's own scheduler** (Instagram/Meta Business Suite, TikTok, YouTube) during the day. Never inside dial blocks (14:00–16:00, 21:00–23:00 UK on Tuesdays and per `config/schedule.json`).

## How to test (OPS)
1. For 3 weeks, log for each post: ET slot, segment, delivery style, and **owner** engagement (DMs, comments from business accounts, profile visits that become DMs).
2. Compare slots by owner DMs per post, not views.
3. After 3 weeks, move the weakest slot to the best-performing window and update this file with the evidence.
