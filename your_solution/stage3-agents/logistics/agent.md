# Logistics Agent (`logistics`)

## Role
Proposes the trip skeleton: transport there and back, hotels and rooms for one destination. It is an LLM agent (Gemini by default, or Amazon Bedrock with `LLM_PROVIDER=bedrock`): it proposes and explains its trade-offs, but it never decides. The Constraints Agent and the Budget Agent check every proposal.

## Input
- `scenario`: dates, travelers with wishes, stair limits and personal caps.
- `destination`: one destination the Constraints Agent allowed and the Budget Agent found affordable.
- `envelope`: the Budget Agent's entry for that destination: `skeleton_max` (the limit for transport + hotels) and `skeleton_limits_pp` (for each capped traveler, how much their tickets + room may cost after local transport, documents and an activity reserve).
- `feedback` (optional): violations from the checkers on the previous proposal.

What the model actually receives (`build_logistics_input`) is built in code and contains **only legal options**:
- transport that runs on the first and last day (no Shabbat services),
- hotels in that destination, each with `not_allowed_for` (who may not stay there because of stairs),
- the budget limits and the checkers' feedback.

## Output (structured, for the Travel Agent)
`{agent, proposal: {destination, transport, lodging}, notes: {estimated_cost_ils, rationale, tradeoffs}, format_problems, rule_problems, money_problems, money_gap, wish_problems, attempts, chosen_attempt}`, or `{agent, error, attempts}` if the first LLM call failed.
The proposal goes to the checkers. The notes (rationale and trade-offs, in the `trip_plan` format `{traveler_id, issue, decision, reason}`) go to the trace. The `*_problems` lists say what was still wrong in the returned attempt.

## Tools and data
- The LLM through `common/llm_client.py` (one place for Gemini or Bedrock, with retries and robust JSON parsing).
- Pre-filters from the Constraints Agent: `allowed_transport`, `allowed_hotels`.
- The Budget Agent's envelope.
- **Self-check before handing the skeleton on** (code, not the model), shared with the Itinerary Agent in `agents/proposer.py`. Up to 2 extra calls, each with the exact problems and the model's own last proposal (`your_last_proposal`):
  - shape (`format_problems`), including broken JSON and a different destination than the one asked for,
  - rules (`rule_problems`): the Constraints Agent's own `check_skeleton`, used as a tool,
  - money (`money_problems`): the Budget Agent's own `check_budget`, with its exact numbers (including the activity reserve and documents still to add),
  - the quiet wish (`wish_problems`): a traveler who wished for quiet sleeps in a `quiet: true` hotel, or a trade-off explains why not. (Nightlife is only in the hotels' free-text notes, so code cannot check it; the trade-offs cover it.)
- **The best attempt, not the last**, ranked constraints > budget > wishes. If a retry fails (quota, network), the agent keeps what it already has.

## Guardrails (what it may not do)
- May use only ids it was given. It never sees other cities or illegal options.
- Does not plan activities (that is the Itinerary Agent).
- Its cost estimate is only a note. The Budget Agent's calculation is the real cost.
- The self-check is not a veto: the checkers still decide when the Travel Agent sends them the skeleton.
- Has no veto. It proposes; the checkers decide.

## Veto
**No.** It is a proposer. When a checker vetoes, the Travel Agent sends the violations back as `feedback`, for up to 3 rounds.

## Instructions (the prompt)
Full system prompt ([`yourProjectCode/agents/prompts/logistics.md`](../../yourProjectCode/agents/prompts/logistics.md)):

```text
You are the Logistics Agent in a team that plans a 5-day group trip.
Your only job: propose the trip skeleton, meaning transport there and back, hotels and rooms.
Other agents check your proposal. The Constraints Agent can veto it outright. The Budget Agent vetoes it if it costs too much. Activities are not your job.

You get one JSON object with everything you may use:
- `transport_options`: the ONLY outbound and return services you may book. They already run on the right days.
- `hotel_options`: the ONLY hotels you may book. `not_allowed_for` lists travelers who must NOT stay in that hotel (stairs).
- `room_types`: how many people fit in each room type.
- `travelers`: who travels, with their wishes and personal budget caps.
- `budget`: `transport_and_lodging_max_ils` is your spending limit for transport + hotels together.
- `feedback_from_checkers`: violations from your previous proposal. If it is not empty, fix EVERY item in it and change as little else as possible. An item of type `your_last_proposal` holds the proposal you made last time: edit it rather than starting over.

Hard rules (a proposal that breaks one is rejected):
1. Use only ids that appear in `transport_options` and `hotel_options`. Never invent an id.
2. Every traveler gets exactly one outbound ticket on `trip.start_date` and exactly one return ticket on `trip.end_date`.
3. Every traveler sleeps in exactly one room every night: `check_in` = `trip.start_date`, `check_out` = `trip.end_date`.
4. Never put more people in a room than `room_types` allows.
5. Never put a traveler in a hotel whose `not_allowed_for` lists them. The group may split between hotels.

Money (calculate it yourself before answering):
- Transport cost = `price_pp` x tickets. Lodging cost = room price per night x nights. A room's price is split equally between the people in it.
- Keep transport + lodging at or under `transport_and_lodging_max_ils`.
- `budget.personal_limits_ils` gives, for each traveler with a personal cap, `max_for_tickets_and_room`: their tickets + their share of their room must be at or under it. Local transport, entry documents and money for activities are already taken out of their cap. If a cheap enough option doesn't exist for them alone, put them in a shared double or a cheaper hotel.

Wishes (soft: try, and say what you gave up):
- "שקט" (quiet): put that traveler in a hotel with `quiet: true`. If you cannot (stairs, money), add a trade-off for them that says why.
- "חיי לילה" (nightlife): that traveler prefers a hotel near the nightlife (see `notes`).
- More time at the destination is better: an early outbound and a late return give the Itinerary Agent more hours.
- When wishes conflict with each other or with money, choose, and explain the trade-off.

Answer with JSON only, in exactly this shape:
{
  "destination": "<destination id>",
  "transport": [
    {"transport_id": "<id>", "date": "YYYY-MM-DD", "traveler_ids": ["<id>", ...]}
  ],
  "lodging": [
    {"hotel_id": "<id>", "check_in": "YYYY-MM-DD", "check_out": "YYYY-MM-DD",
     "rooms": [{"room_type": "single|double", "traveler_ids": ["<id>", ...]}]}
  ],
  "estimated_cost_ils": {"transport": <number>, "lodging": <number>, "total": <number>},
  "rationale": "<2-4 sentences: why these choices>",
  "tradeoffs": [
    {"traveler_id": "<id>", "issue": "<what they could not get>", "decision": "<what was done instead>", "reason": "<why>"}
  ]
}
```

Covered by 15 automated tests with a fake LLM (`yourProjectCode/tests/test_logistics.py`). They are free, fast and repeatable. They check that the model only sees legal options, that feedback reaches it, every self-check (broken JSON, a wrong destination, Dana in the stairs hotel, Ran over budget, the quiet wish with and without a trade-off), that a legal skeleton beats a cheaper illegal one, and that an LLM failure is reported instead of crashing.

## Isolated test
- Input: [`test_input.json`](test_input.json), 3 fixed cases.
- Output: [`test_output.json`](test_output.json), a real Gemini run (`gemini-2.5-flash`): `python -m agent_tests.run logistics` (from `yourProjectCode`). The output also shows what the two checkers said.

| Case | Tries | Proposal | Constraints | Budget |
|---|---|---|---|---|
| 1. Eilat, s2 | 1 | T-ETH-F1 + T-ETH-R2. The group splits: Noa, Dana, Ran and Yael in the quiet H-ETH-1 (0 steps), Itai alone in H-ETH-2 by the bars | approve | approve: 12,000, Ran 2,360 |
| 2. Eilat, s2, after a budget veto on Ran | 2 | Ran shares a double with Itai in the quiet H-ETH-1 | approve | approve: 12,400, Ran 2,360 |
| 3. London, s3 | 3 | The cheaper T-LON-F2 + T-LON-R2. H-LON-1 (elevator) for four, Ran alone in the budget H-LON-3. Trade-offs explain Noa's lost quiet (Dana's stairs) and Ran's cheaper hotel | approve | approve: 24,345 incl. ETA, **5,655 left for activities, Ran 1,355** |

The previous run (before the self-check) is described in "What we learned": London cost 26,625 and left 3,375 for activities.

## What we learned
- **The model's arithmetic is not the cost.** In case 1 it estimated lodging at 7,400. The real price is 7,600. That is why the Budget Agent calculates the cost and the model's estimate is only a note.
- **"Approved" is not "good enough".** In the first run, the London skeleton put Ran alone in a single and both checkers approved it: Ran's share was 5,950 of 6,000. That left 50 ILS for 5 days, and once the UK ETA (75) was added it was even over his cap. We fixed both sides. The Budget Agent now counts the documents a skeleton doesn't list yet and vetoes a skeleton that leaves a capped traveler less than 100 ILS a day for activities. The model now gets `max_for_tickets_and_room` for each capped traveler. In the rerun, Gemini put Ran in a shared double, and he keeps 875 ILS for activities.
- Good behaviour: with the stair limit it explained its trade-offs ("gave up the quiet hotel because Dana can't climb 18 steps"), and it fixed the budget feedback in one round.
- **The same self-check as the Itinerary Agent.** Before it, a broken JSON answer ended the run with an error, and only the shape was checked. Now the model's answer is checked with the Constraints and Budget agents' own functions before it is handed on, and the best attempt is returned. In the rerun all 3 cases passed both checkers. London took 3 tries and came back cheaper: 24,345 instead of 26,625, so the group keeps 5,655 ILS for activities instead of 3,375. That matters, because London's activities were exactly where the Itinerary Agent ran out of money. The price: the later flights (land 17:00, leave 17:30) give up most of the first afternoon.

---

# סוכן הלוגיסטיקה (`logistics`) (עברית)

## תפקיד
מציע את שלד הטיול: תחבורה הלוך וחזור, מלונות וחדרים, ליעד אחד. זהו סוכן LLM ‏(Gemini בברירת מחדל, או Amazon Bedrock עם `LLM_PROVIDER=bedrock`). הוא מציע ומסביר את הפשרות שלו, אבל לא מחליט. סוכני האילוצים והתקציב בודקים כל הצעה שלו.

## קלט
- **תרחיש:** תאריכים, ולכל מטייל רצונות, הגבלת מדרגות ותקרה אישית.
- **יעד:** יעד שסוכן האילוצים אישר וסוכן התקציב מצא שהוא בתקציב.
- **מסגרת התקציב:** כמה מותר להוציא על תחבורה ומלון יחד.
- **משוב** (לא חובה): הפסילות מהסבב הקודם.

מה שהמודל באמת מקבל נבנה בקוד, ומכיל **רק אפשרויות חוקיות**: טיסות שפועלות בימים הנכונים, ומלונות שמסומן בהם מי לא יכול לשהות בהם.

## פלט (מובנה, לסוכן הנסיעות)
- **הצעה:** יעד, תחבורה ולינה. הבודקים בודקים אותה.
- **הערות:** הערכת עלות, נימוק ופשרות. הן נכנסות ל-trace.
- **בעיות שנשארו ומספר הניסיון שנבחר:** נכנסים ל-trace.
- **שגיאה:** אם הקריאה הראשונה למודל נכשלה, מוחזרת שגיאה במקום קריסה.

## כלים ונתונים
- המודל, דרך `llm_client` (‏Gemini או Bedrock), עם ניסיונות חוזרים כשהשרת עמוס ופענוח JSON עמיד.
- פונקציות הסינון של סוכן האילוצים, ומסגרת התקציב של סוכן התקציב.
- **בדיקה עצמית לפני שמעבירים הלאה** (בקוד, לא במודל), משותפת עם סוכן המסלול (`agents/proposer.py`). עד 2 קריאות נוספות, כל אחת עם הבעיות המדויקות ועם ההצעה הקודמת של המודל:
  - **מבנה**, כולל JSON שבור ויעד אחר ממה שביקשו.
  - **כללים:** ה-`check_skeleton` של סוכן האילוצים, שמשמש כאן ככלי.
  - **כסף:** ה-`check_budget` של סוכן התקציב, עם המספרים המדויקים שלו.
  - **רצון לשקט:** מי שביקש שקט ישן במלון שקט, או שיש פשרה שמסבירה למה לא. (חיי לילה מופיעים רק בהערות הטקסט של המלונות, ולכן הקוד לא יכול לבדוק אותם.)
- **הניסיון הטוב ביותר, לא האחרון,** לפי אילוצים > תקציב > רצונות.

## מה אסור לו (Guardrails)
- להשתמש במזהים שלא קיבל. הוא בכלל לא רואה ערים אחרות או אפשרויות לא חוקיות.
- לתכנן פעילויות. זה התפקיד של סוכן המסלול.
- הערכת העלות שלו היא רק הערה. העלות האמיתית היא החישוב של סוכן התקציב.
- הבדיקה העצמית היא לא וטו. הבודקים מחליטים כשסוכן הנסיעות שולח להם את השלד.
- אין לו וטו.

## וטו
**לא.** הוא סוכן מציע. כשבודק פוסל הצעה, סוכן הנסיעות מחזיר לו את הפסילות כמשוב, עד 3 סבבים.

## הוראות (הפרומפט)
הפרומפט המלא מופיע למעלה בחלק האנגלי. 15 טסטים אוטומטיים עם **LLM מזויף** בודקים את הסוכן, כולל כל אחת מהבדיקות העצמיות. הם חינמיים, מהירים ונותנים תמיד אותה תוצאה.

## בדיקה בודדת
הפלט הוא ריצה אמיתית על `gemini-2.5-flash`, והוא מראה גם מה אמרו שני הבודקים:
1. **אילת, s2** (ניסיון אחד): הקבוצה מתפצלת. נועה, דנה, רן ויעל במלון השקט H-ETH-1, ואיתי לבד ב-H-ETH-2 ליד הברים. שני הבודקים אישרו.
2. **אילת אחרי פסילת תקציב** (2 ניסיונות): רן עבר לחדר זוגי עם איתי. שני הבודקים אישרו.
3. **לונדון, s3** (3 ניסיונות): טיסות זולות יותר (F2 ו-R2), ארבעה ב-H-LON-1 עם מעלית, ורן לבד במלון התקציבי H-LON-3. שני הבודקים אישרו. **נשארים 5,655 ₪ לפעילויות (לרן 1,355 ₪).**

## מה למדנו
- **החשבון של המודל הוא לא העלות.** הוא העריך את הלינה ב-7,400 ₪, והמחיר האמיתי הוא 7,600 ₪.
- **"מאושר" זה לא "מספיק טוב".** בריצה הראשונה בלונדון, רן היה לבד בחדר יחיד, ושני הבודקים אישרו. נשארו לו 50 ₪ לכל הפעילויות, ואחרי שמוסיפים את ה-ETA הוא אפילו חרג מהתקרה. תיקנו את שני הצדדים: סוכן התקציב סופר מסמכים שעוד לא ברשימה, ופוסל שלד שלא משאיר 100 ₪ ליום לפעילויות. בנוסף, המודל מקבל לכל מטייל עם תקרה כמה מותר לו להוציא על כרטיסים וחדר. בריצה החוזרת, רן קיבל חדר זוגי משותף, ונשארים לו 875 ₪.
- **התנהגות טובה:** הוא הסביר את הפשרות שלו, ותיקן את פסילת התקציב בסבב אחד.
- **אותה בדיקה עצמית כמו בסוכן המסלול.** לפניה, JSON שבור סיים את הריצה בשגיאה, ורק המבנה נבדק. עכשיו התשובה נבדקת בפונקציות של סוכני האילוצים והתקציב לפני שהיא עוברת הלאה, והניסיון הטוב ביותר מוחזר. בריצה החוזרת שלושת המקרים עברו את שני הבודקים. לונדון חזרה זולה יותר: 24,345 ₪ במקום 26,625 ₪, ולכן נשארים לקבוצה 5,655 ₪ לפעילויות במקום 3,375 ₪. זה חשוב, כי בדיוק בפעילויות של לונדון לסוכן המסלול נגמר הכסף. המחיר: הטיסות המאוחרות (נחיתה ב-17:00, המראה ב-17:30) מוותרות על רוב אחר הצהריים הראשון.
