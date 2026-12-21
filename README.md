# 🧳 The Trip Quest

**A team of AI agents that plans a group trip, and knows when to say "this can't be done".**
My solution to the Place IL academy challenge *The Trip Quest*.

---

## Meet the travelers

Noa is organizing a 5-day trip for her team. Five friends, five different needs:

![The team going on the trip](your_solution/assets/the-travelers.png)

| | Traveler | What makes it hard |
|---|---|---|
| 🏞️ | **Noa** | Organizes the trip. Wants quiet and nature |
| 🪜 | **Dana** | Can't climb more than 10 stairs |
| 🌙 | **Itai** | Vegetarian, and wants nightlife |
| ₪ | **Ran** | Has a small personal budget |
| 🛂 | **Yael** | Her passport expires on 2027-05-20 |

Three possible destinations: **Eilat**, **Athens** and **London**. Each has its own flights, hotels, activities, prices and entry rules.
And four scenarios to solve, each with a different budget and a different twist:

| | Scenario | The twist |
|---|---|---|
| s1 | **Hitting the road** | A generous budget: 38,000 ILS |
| s2 | **A packed weekend** | The trip crosses Shabbat, the budget is tight, and the wishes clash |
| s3 | **The fine print** | Athens looks tempting... until you read the passport rules |
| s4 | **Management's demands** | Abroad only, 17,000 ILS. Is it even possible? |

---

## Why not just ask one AI?

That was stage 1: one agent, one prompt, all the data. It failed in ways that would have ruined the trip:

- 🛂 It **invented a passport rule** and ruled London out for Yael (her passport is fine for London).
- 🤷 It gave Ran a passport problem he **doesn't have**.
- 🧮 It said Ran's budget fits **nowhere**, without calculating a single price. A valid plan existed.
- 🏖️ It **forgot Eilat**, the one destination that works for everyone in s3.
- 📭 Its "alternatives" were **empty**: names of rules, with no plan behind them.

The lesson: an LLM **guesses** where it should **check**. So the team is built around one rule:

> ### LLM agents propose. Code checks.
> Anything that can be calculated or looked up (prices, passport dates, stairs, opening hours) is never left to a model's judgment.

---

## The team

![The trip planning team](your_solution/stage2-team-design/team-diagram.svg)

| | Agent | Kind | Its job |
|---|---|---|---|
| 🧭 | **Travel Agent** | The manager | Runs the team and passes every message. Sends rejected proposals back (up to 3 rounds). Asks Noa when there's no way to satisfy everyone |
| ⚖️ | **Constraints Agent** | Checker, pure code | **Absolute veto**: passports, entry rules, stairs, vegetarian food, opening hours, Shabbat |
| 💰 | **Budget Agent** | Checker, pure code | **Negotiable veto**: the group budget and Ran's cap. Every "no" comes with calculated ways to save |
| ✈️ | **Logistics Agent** | Proposer, LLM | Destination, flights, hotel, who shares a room |
| 🗓️ | **Itinerary Agent** | Proposer, LLM | What everyone does each day |

When the checkers disagree (Budget says *"take the cheaper hotel"*, Constraints says *"it has 24 stairs, Dana can't"*), the order is fixed:
**rules first, then money, then wishes.**

---

## How a plan is made

1. ⚖️ **Screen the destinations.** Athens is out before anything is booked: Yael's passport is too close to expiring for its entry rules.
2. 💰 **Set the budget envelope.** What does the cheapest possible trip to each destination cost? In s2, London doesn't fit, so it's out too.
3. 🧭 **Rank what's left.** The LLM's one decision, double-checked by code.
4. ✈️ **Book the skeleton**: flights, hotel, rooms. Both checkers check it.
5. 🗓️ **Fill the days.** This happens only after the skeleton is approved, because landing times decide how much of each day is free.
6. ❌ **Vetoed?** The proposer gets the exact reasons and tries again, up to 3 rounds.
7. ✅ **A plan is ready** only when both checkers approve it. Every wish that wasn't met is written down as a trade-off. Nothing is compromised silently.

Every message between agents is logged in a **trace**. This is a real moment from s4, while the team builds the "Eilat instead of abroad" alternative
(from the demo run, where the self-check is off so the vetoes between agents are easy to see):

```text
🗓️ itinerary    propose  Days: 12 activities in 5 days
🧭 travel_agent revise   Removes repeats before checking (the same person in the same activity twice keeps the first visit)
⚖️ constraints  veto     activity: A-ETH-07 needs at least 180 minutes
💰 budget       veto     group budget: Total 17825 ILS is over the group budget of 17000 ILS
🧭 travel_agent revise   Sends it back to itinerary (1 rule vetoes, 1 budget vetoes)
🗓️ itinerary    revise   Days: 8 activities in 5 days
⚖️ constraints  approve  Approved
💰 budget       veto     group budget: Total 17025 ILS is over the group budget of 17000 ILS
🧭 travel_agent revise   Sends it back to itinerary (0 rule vetoes, 1 budget vetoes)
🗓️ itinerary    revise   Days: 4 activities in 5 days
⚖️ constraints  approve  Approved
💰 budget       approve  Approved, 2,775 ILS left
```
*(shortened)*

---

## The results

The official self-validator: **"הכול עבר. אפשר להגיש."** (*"Everything passed. Ready to submit."*)

| Scenario | Result |
|---|---|
| s1 · Hitting the road | ✅ **Eilat**, 20,205 of 38,000 ILS |
| s2 · A packed weekend | ✅ **Eilat**, 16,225 of 17,500 ILS. London is ruled out by the budget before anything is booked |
| s3 · The fine print | ✅ **Eilat**, 17,385 of 30,000 ILS. The passport rule caught the tempting Athens |
| s4 · Management's demands | 🛑 **No plan meets every demand**, so the team asks Noa |

Is it luck? Each scenario ran **3 more times**: **12 of 12 runs passed**, always with the same answer.

### When it can't be done (s4)

Eilat isn't abroad. Athens won't let Yael in. London costs at least 21,305 ILS against a budget of 17,000.
Instead of a vague "impossible", the team builds **three complete, checked plans** and asks one question:

> **Noa, it isn't possible to meet every demand at once. Which compromise do you prefer?**
> 1. 🏖️ **Eilat**, 16,825 ILS: in Israel instead of abroad
> 2. 🏛️ **Athens**, 14,650 ILS: without Yael
> 3. 🎡 **London**, 26,595 ILS: 9,595 over the budget, and 775 over Ran's cap

It will never offer *"ignore Yael's passport"*. That isn't a compromise: she wouldn't be allowed on the plane.

---

## Run it yourself

Built with **Python 3** and the **Google Gemini API** (`gemini-2.5-flash`), with Claude Code as a coding assistant. Amazon Bedrock works too (one setting).

From `your_solution/yourProjectCode`, in PowerShell (on macOS/Linux use `python3` and `source .venv/bin/activate`):

```powershell
py -m venv .venv; .venv\Scripts\Activate.ps1; pip install -r requirements.txt
copy .env.example .env                    # put your GEMINI_API_KEY in .env
python -m orchestrator.run s1 s2 s3 s4    # the whole team -> your_solution/outputs/
python ../../instructions_and_data/selfValidationTool/validate.py
python -m pytest -q                       # 178 automated tests, no API key needed
```

Want to watch the agents argue? `python -m orchestrator.run --no-self-check` turns off each proposer's self-check, so the checkers have to catch the mistakes themselves: a bar planned at noon, 14 stairs for Dana, a broken date.

---

## What's inside

| Folder | What you'll find |
|---|---|
| [`stage1-single-agent/`](your_solution/stage1-single-agent/) | The single agent, and the failure log that shaped the team |
| [`stage2-team-design/`](your_solution/stage2-team-design/) | Roles, who can veto whom, the team diagram |
| [`stage3-agents/`](your_solution/stage3-agents/) | Each agent defined and tested on its own |
| [`stage4-travel-agent/`](your_solution/stage4-travel-agent/) | The Travel Agent: flow diagram, stop rules, the veto-loop demo, stability runs |
| [`outputs/`](your_solution/outputs/) | The final `trip_plan` and `trace` for each scenario |
| [`yourProjectCode/`](your_solution/yourProjectCode/) | All the code and tests ([its own README](your_solution/yourProjectCode/README.md)) |
| `instructions_and_data/` | The challenge's scenarios, data and validator (by Place IL, unchanged) |

---

<sub>The challenge, its materials in `instructions_and_data/` and the travelers illustration are the property of **Place IL** and may not be used outside the challenge without its written permission. © Place IL</sub>
