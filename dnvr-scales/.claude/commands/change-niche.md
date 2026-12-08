---
description: Switch the target niche for all agents (creates the niche file if new)
argument-hint: "<niche-slug or description>"
---
Change the target niche to: $ARGUMENTS
1. `./dnvr niche list`. If it exists, `./dnvr niche set <slug>`.
2. If it's new: `./dnvr niche new <slug> --name "..." --short-name "..." --who "..."`, then fill `config/niches/<slug>.json` (audience, buyers, pain points as hypotheses, keyword bank, seasonality, offer angle). Leave `facts` empty unless you have a real source with a URL, and leave `guarantee` null unless I confirm one. Then `./dnvr niche set <slug>`.
3. Confirm with `./dnvr config` and tell me what changes for tomorrow's batch. Already-scripted videos keep their old niche.
