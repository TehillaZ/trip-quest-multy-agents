# Itinerary Agent (`itinerary`)

## Role
Fills an approved skeleton with daily activities: who does what, on which date, from when to when. It is an LLM agent (Gemini by default, or Amazon Bedrock with `LLM_PROVIDER=bedrock`): it proposes and explains its trade-offs, but it never decides. The Constraints Agent (`check_plan`) and the Budget Agent (`check_budget`) check every plan.

## Input
- `scenario`: dates, travelers with wishes, stair limits, diet and personal caps.
- `skeleton`: transport + lodging that both checkers already approved (from the Logistics Agent).
- `feedback` (optional): violations from the checkers on the previous plan.

What the model actually receives (`build_itinerary_input`) is built in code, so the model chooses and code calculates:
- **for every date, only the activities open that day**, with that day's real hours (Friday closes early, most places are closed on Shabbat) and a `latest_start` (close - duration, or the departure time of a tour that leaves once a day),
- **only activities someone may join**, each with `allowed_travelers` (stairs and diet already filtered by the Constraints Agent's `allowed_activities`), and only travelers who are on this trip,
- `time_limits`: when each traveler reaches the hotel on day 1 (landing + transfer) and when they must leave on the last day (departure - check-in buffer - transfer),
- `activity_money`: what is left for activities after transport, rooms, local transport and entry documents, for the group and for each capped traveler.

## Output (structured, for the Travel Agent)
`{agent, proposal, notes: {estimated_activities_cost_ils, rationale, tradeoffs}, format_problems, rule_problems, money_problems, repeat_problems, wish_problems, money_gap, attempts, chosen_attempt}`, or `{agent, error, attempts}` if the first LLM call failed.
- `proposal` is the **full plan**: the skeleton (copied, never changed), the model's `days`, and `documents`.
- `documents` are added **by code**, not by the model: every traveler gets every document the destination needs (`DOC-UK-ETA` for London). It is a rule, not a choice.
- `tradeoffs` use the output format of `trip_plan`: `{traveler_id, issue, decision, reason}`.
- The `*_problems` lists say what was still wrong in the returned attempt, and `chosen_attempt` says which attempt it was. They go to the trace.

## Tools and data
- The LLM through `common/llm_client.py`.
- Pre-filters from the Constraints Agent (`allowed_activities`, `opening_hours`, `free_time_window`) and the Budget Agent's cost sheet.
- **Self-check before handing the plan on** (code, not the model). Up to 2 extra calls, each with the exact problems and the days the model proposed last time (`your_last_days`), so it edits instead of starting over:
  - shape (`format_problems`), including broken JSON,
  - rules (`rule_problems`): the Constraints Agent's own `check_plan`, used as a tool,
  - money (`money_problems`): code adds up the prices and says by exactly how much the group or a traveler is over,
  - repeats (`repeat_problems`): the same traveler in the same activity twice (meals may repeat: the vegetarian restaurant is Itai's only option),
  - wishes (`wish_problems`): every wish ("quiet", "nature", "nightlife") needs at least one matching activity, or a trade-off for that traveler that explains why not.
- **The best attempt, not the last.** Attempts are ranked in the team's priority order, constraints > budget > wishes: well-formed first, then the fewest broken rules, then the smallest overspend (`money_gap`), then the fewest other problems. If a retry fails (quota, network), the agent keeps what it already has.

## Guardrails (what it may not do)
- May use only activity ids it was given, and only for travelers listed in `allowed_travelers`.
- Cannot change transport, hotels, rooms or the destination: anything the model writes about them is ignored.
- Does not decide documents.
- The self-check is not a veto: if problems remain after the extra tries, the plan still goes to the checkers, and they decide. Running `check_plan` inside the agent only lets it fix mistakes early.
- Has no veto. It proposes; the checkers decide.

## Veto
**No.** It is a proposer. When a checker vetoes, the Travel Agent sends the violations back as `feedback`, for up to 3 rounds.

## Instructions (the prompt)
Full system prompt ([`yourProjectCode/agents/prompts/itinerary.md`](../../yourProjectCode/agents/prompts/itinerary.md)):

```text
You are the Itinerary Agent in a team that plans a 5-day group trip.
Your only job: fill the trip days with activities. Transport, hotels and entry documents are already decided; do not change them.
Other agents check your plan. The Constraints Agent can veto it outright. The Budget Agent vetoes it if it costs too much.

You get one JSON object with everything you may use:
- `dates`: every date of the trip. `open_activities` lists the activities open on THAT date, with THAT date's opening hours (already adjusted for Friday and Shabbat).
- `activity_options`: details of every activity (price, duration, quiet, category). `allowed_travelers` lists who may join each one (stairs and diet are already checked).
- `time_limits`: on the first day a traveler is free only from `free_from`; on the last day every activity must end by `done_by`.
- `travelers`: who travels, with their wishes.
- `activity_money`: `group_max_ils` is the most the whole group may spend on activities; `personal_max_ils` is the most each capped traveler may spend on their own activities.
- `feedback_from_checkers`: violations from your previous plan. If it is not empty, fix EVERY item in it and change as little else as possible. An item of type `your_last_days` holds the days you proposed last time: edit those days rather than starting over.

Hard rules (a plan that breaks one is rejected):
1. Use only ids from `activity_options`. Put a traveler in an activity only if `allowed_travelers` lists them.
2. On each date, use only activities listed in that date's `open_activities`. An activity missing from a date is closed that day.
3. Opening hours: start at or after that date's `open` and end at or before that date's `close`. Never start after that date's `latest_start`: later, the activity cannot fit before closing. When `open` and `latest_start` are equal, it leaves once a day at exactly that time.
4. Each activity lasts at least `duration_min` minutes (`end` - `start`).
5. First day: no traveler starts before their `free_from`. Last day: no traveler ends after their `done_by`.
6. A traveler is never in two activities at the same time on the same date.
7. Times are "HH:MM" (24 hours), dates are taken from `dates`.

Money (calculate it yourself before answering):
- An activity costs `price_pp` for every traveler in it. Meals cost money only through activities with category "food".
- Keep the sum of all activities at or under `activity_money.group_max_ils`.
- For each traveler in `personal_max_ils`, the sum of their own activities must be at or under their number. They may skip a paid activity and have free time instead; free activities (price 0) are fine.

Wishes (soft: try, and say what you gave up):
- "שקט" (quiet): activities with `quiet: true`, away from crowded places.
- "טבע" (nature): activities with category "nature".
- "חיי לילה" (nightlife): evening activities with category "nightlife".
- Variety: never put a traveler in the same activity twice during the trip. Restaurants (category `food`) are the exception: a second meal at the same restaurant is fine.
- Build from free and cheap activities first, then add paid ones while the sums allow. A traveler in `personal_max_ils` joins only the paid activities that fit their number.
- The group may split: not everyone has to do every activity. Give every traveler at least one activity for EACH of their wishes, and at least one activity on most days.
- If a wish cannot be met (no money, no matching activity they may join), add a trade-off for that traveler that says so.
- When wishes conflict with each other, with money or with the rules, choose, and explain the trade-off.

Answer with JSON only, in exactly this shape:
{
  "days": [
    {"date": "YYYY-MM-DD",
     "items": [{"activity_id": "<id>", "start": "HH:MM", "end": "HH:MM", "traveler_ids": ["<id>", ...]}]}
  ],
  "estimated_activities_cost_ils": {"total": <number>, "per_traveler": {"<id>": <number>}},
  "rationale": "<2-4 sentences: how the days were built>",
  "tradeoffs": [
    {"traveler_id": "<id>", "issue": "<what they could not get>", "decision": "<what was done instead>", "reason": "<why>"}
  ]
}
List every date in `dates`, even a date with no items.
```

Covered by 28 automated tests with a fake LLM (`yourProjectCode/tests/test_itinerary.py`):
- what the model sees: open activities and hours per date, `latest_start`, filtered activities, free hours, the money left,
- that a good plan passes both checkers, that the model cannot change the skeleton, and that a rule-breaking plan reaches the checkers,
- every self-check (broken JSON, rules, sums, repeats, wishes, an explained missed wish),
- the choice of the best attempt, including "a legal plan beats a cheaper illegal one", and a failed retry that keeps the first answer.

## Isolated test
- Input: [`test_input.json`](test_input.json), 3 fixed cases. Each skeleton is one the Logistics Agent proposed and both checkers approved.
- Output: [`test_output.json`](test_output.json), a real Gemini run (`gemini-2.5-flash`): `python -m agent_tests.run itinerary` (from `yourProjectCode`). The output also shows what the two checkers said.

| Case | Tries (chosen) | Constraints | Budget |
|---|---|---|---|
| 1. Eilat, s2 | 3 (3rd) | approve | approve: activities 4,775, 325 left. Noa gets quiet nature, Itai two nights out. Two repeats left (soft) |
| 2. Eilat, s2, after a veto | 3 (3rd) | approve: nothing on Shabbat except the open nightlife, the jeep trip moved to Friday 08:00-13:00 | **veto**: group over by 25 ILS |
| 3. London, s3 | 3 (**1st**: later tries were worse) | approve | **veto**: group over by 890, Ran by 30 |

## What we learned
- **Filtering before the model works; asking the model does not always.** Stairs and diet were never broken in any run, because the model never saw an illegal option. Opening days and hours, which it had to read itself, broke again and again (the spa on Shabbat, the British Museum until 18:15 when it closes at 17:00). Once code gave each date its own open list and a `latest_start`, **the Constraints Agent approved all 3 cases** for the first time.
- **The model cannot add up.** In the first run it wrote that Ran's activities cost 710 ILS; they cost 1,110. So code adds up the prices and sends back the exact gap and the model's own last days. It narrows the gap (case 2 ended 1,305 ILS over in run 5 and 25 over in the final run) but does not always close it.
- **A broken JSON answer is a shape problem, not a crash.** It happened in several runs; each time the next call fixed it.
- **The prompt alone did not stop repeats.** Counting them in code helped, but some still remain. Repeats are soft, so they are reported and not blocking. Since stage 4, the Travel Agent removes the leftover repeats by code before the checkers see the plan (removing a person from an activity cannot break a rule, and it saves money).
- **"Best" must follow the team's priorities.** The first version ranked attempts by money only and once picked a cheaper plan that broke opening hours. Now rules come first: a legal plan always beats a cheaper illegal one (constraints > budget > wishes). In the final run, London returned attempt 1 because attempts 2 and 3 were worse.
- **One run is not proof.** With the same cases and temperature 0.2, the results moved from run to run. That is why the system does not depend on one answer: in stage 4 the Travel Agent runs up to 3 veto rounds, and the Budget Agent's `savings_options` already hold deterministic fixes (for example, "ran skips A-ETH-02, saves 220").

| Run | What changed | Constraints approved | Budget approved |
|---|---|---|---|
| 1 | first version | 2 of 2 answered (1 broken JSON) | 0 of 3 |
| 2-4 | money and repeat self-checks, a retry on broken JSON | 3, 3, 2 of 3 | 2, 2, 1 of 3 |
| 5 | per-date open list, best attempt, wish check | 2 of 3 | 1 of 3 |
| 6 | + `check_plan` in the self-check, legal beats cheap | 2 of 3 | 2 of 3 |
| 7 (final) | + `latest_start` | **3 of 3** | 1 of 3 (case 2 over by 25) |

---

# סוכן המסלול (`itinerary`) (עברית)

## תפקיד
ממלא שלד שכבר אושר בפעילויות יומיות: מי עושה מה, באיזה תאריך ובאיזו שעה. זהו סוכן LLM ‏(Gemini בברירת מחדל, או Amazon Bedrock). הוא מציע ומסביר את הפשרות שלו, אבל לא מחליט. סוכן האילוצים (`check_plan`) וסוכן התקציב (`check_budget`) בודקים כל תוכנית שלו.

## קלט
- **תרחיש:** תאריכים, ולכל מטייל רצונות, מדרגות, תזונה ותקרה אישית.
- **שלד:** תחבורה ולינה ששני הבודקים כבר אישרו (מסוכן הלוגיסטיקה).
- **משוב** (לא חובה): הפסילות מהסבב הקודם.

מה שהמודל באמת מקבל נבנה בקוד. **המודל בוחר, והקוד מחשב:**
- **לכל תאריך, רק הפעילויות שפתוחות באותו יום**, עם השעות האמיתיות של אותו יום (שישי נסגר מוקדם, רוב המקומות סגורים בשבת), ו**שעת התחלה אחרונה** (שעת סגירה פחות משך הפעילות, או שעת היציאה של סיור שיוצא פעם אחת ביום).
- **רק פעילויות שמישהו יכול להצטרף אליהן**, ולכל אחת רשימה של מי מותר לו (מדרגות ותזונה כבר מסוננות בקוד).
- **חלון זמן:** מתי כל מטייל מגיע למלון ביום הראשון, ומתי הוא חייב לצאת ביום האחרון.
- **כסף לפעילויות:** כמה נשאר אחרי טיסות, חדרים, תחבורה מקומית ומסמכים, לקבוצה ולכל מטייל עם תקרה.

## פלט (מובנה, לסוכן הנסיעות)
- **הצעה:** התוכנית המלאה. השלד מועתק בלי שינוי, הימים מהמודל, והמסמכים **מהקוד**: כל מטייל מקבל כל מסמך שהיעד דורש (ETA ללונדון). זה כלל, לא בחירה.
- **הערות:** הערכת עלות, נימוק ופשרות בפורמט של `trip_plan`. הן נכנסות ל-trace.
- **בעיות שנשארו ומספר הניסיון שנבחר:** הם נכנסים ל-trace.

## כלים ונתונים
- המודל, דרך `llm_client`.
- פונקציות הסינון של סוכן האילוצים, וחישוב העלויות של סוכן התקציב.
- **בדיקה עצמית לפני שמעבירים הלאה** (בקוד, לא במודל). עד 2 קריאות נוספות, כל אחת עם הבעיות המדויקות ועם הימים שהמודל הציע בפעם הקודמת, כדי שיתקן ולא יתחיל מהתחלה:
  - **מבנה**, כולל JSON שבור.
  - **כללים:** ה-`check_plan` של סוכן האילוצים, שמשמש כאן ככלי.
  - **כסף:** הקוד מחבר את המחירים ואומר בדיוק בכמה הקבוצה או מטייל חורגים.
  - **חזרות:** אותו מטייל באותה פעילות פעמיים (ארוחות מותר לחזור: המסעדה הצמחונית היא האפשרות היחידה של איתי).
  - **רצונות:** לכל רצון ("שקט", "טבע", "חיי לילה") צריכה להיות לפחות פעילות אחת שמתאימה לו, או פשרה שמסבירה למה לא.
- **הניסיון הטוב ביותר, לא האחרון.** הניסיונות מדורגים לפי סדר העדיפויות של הצוות, אילוצים > תקציב > רצונות: קודם מבנה תקין, אחר כך הכי מעט הפרות כללים, אחר כך החריגה הכי קטנה בכסף. אם קריאה חוזרת נכשלת (מכסה, רשת), הסוכן שומר את מה שכבר יש לו.

## מה אסור לו (Guardrails)
- להשתמש במזהים שלא קיבל, או לשבץ מטייל שלא מופיע ברשימת המותרים.
- לשנות טיסות, מלונות, חדרים או יעד. מה שהמודל כותב עליהם פשוט לא נלקח.
- להחליט על מסמכים.
- הבדיקה העצמית היא לא וטו. אם נשארו בעיות, התוכנית עוברת לבודקים, והם מחליטים. הרצת `check_plan` בתוך הסוכן רק עוזרת לו לתקן מוקדם.

## וטו
**לא.** הוא סוכן מציע. כשבודק פוסל תוכנית, סוכן הנסיעות מחזיר לו את הפסילות כמשוב, עד 3 סבבים.

## הוראות (הפרומפט)
הפרומפט המלא מופיע למעלה בחלק האנגלי. 28 טסטים אוטומטיים עם **LLM מזויף** בודקים את הסוכן: מה המודל רואה, כל אחת מהבדיקות העצמיות, ובחירת הניסיון הטוב ביותר (כולל "תוכנית חוקית מנצחת תוכנית זולה ולא חוקית").

## בדיקה בודדת
הפלט הוא ריצה אמיתית על `gemini-2.5-flash`, והוא מראה גם מה אמרו שני הבודקים:
1. **אילת, s2:** **שני הבודקים אישרו.** נשארו 325 ₪. נועה קיבלה טבע שקט, ואיתי שני ערבי בילוי. נשארו שתי חזרות (רכות).
2. **אילת אחרי פסילה:** סוכן האילוצים אישר: בשבת רק חיי הלילה שפתוחים, והג'יפים עברו לשישי 08:00–13:00. **סוכן התקציב פסל: חריגה של 25 ₪ בלבד.**
3. **לונדון, s3:** נבחר **הניסיון הראשון**, כי השניים שאחריו היו גרועים יותר. סוכן האילוצים אישר. **סוכן התקציב פסל:** חריגה של 890 ₪, ורן חורג ב-30 ₪.

## מה למדנו
- **סינון לפני המודל עובד, ובקשה מהמודל לא תמיד.** מדרגות ותזונה לא נשברו באף ריצה. ימים ושעות פתיחה, שהמודל היה צריך לקרוא בעצמו, נשברו שוב ושוב (ספא בשבת, המוזיאון הבריטי עד 18:15 כשהוא נסגר ב-17:00). אחרי שהקוד נתן לכל תאריך רשימה משלו ושעת התחלה אחרונה, **סוכן האילוצים אישר את כל 3 המקרים** בפעם הראשונה.
- **המודל לא יודע לחבר.** הוא כתב שהפעילויות של רן עולות 710 ₪, והן עלו 1,110 ₪. הבדיקה בקוד מצמצמת את הפער (מקרה 2 הסתיים בחריגה של 1,305 ₪ בריצה 5, ושל 25 ₪ בריצה האחרונה), אבל לא תמיד סוגרת אותו.
- **JSON שבור הוא בעיית מבנה, לא קריסה.** זה קרה בכמה ריצות, ובכל פעם הקריאה הבאה תיקנה את זה.
- **הפרומפט לבד לא עצר חזרות.** ספירה בקוד עזרה, אבל עדיין נשארות כמה. חזרות הן רכות, ולכן הן מדווחות ולא חוסמות. משלב 4, סוכן הנסיעות מוריד בקוד את החזרות שנשארו, לפני שהבודקים רואים את התוכנית (הורדת אדם מפעילות לא יכולה לשבור חוק, והיא חוסכת כסף).
- **"הכי טוב" חייב ללכת לפי סדר העדיפויות.** הגרסה הראשונה דירגה ניסיונות רק לפי כסף, ופעם אחת בחרה תוכנית זולה יותר ששוברת שעות פתיחה. עכשיו כללים קודמים: תוכנית חוקית תמיד מנצחת תוכנית זולה ולא חוקית.
- **ריצה אחת היא לא הוכחה.** עם אותם מקרים וטמפרטורה 0.2, התוצאות זזו מריצה לריצה (הטבלה בחלק האנגלי). לכן המערכת לא תלויה בתשובה אחת: בשלב 4 סוכן הנסיעות מריץ עד 3 סבבי וטו, ולסוכן התקציב כבר יש תיקונים קבועים בקוד (למשל "רן מוותר על הג'יפים, חוסך 220 ₪").
