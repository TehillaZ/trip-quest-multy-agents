# Travel Agent (`travel_agent`, orchestrator)

## Role
Runs the team: decides the order of work, routes every message between the specialists, sends vetoed proposals back for revision (up to 3 rounds), and when the constraints cannot all be met, stops and asks Noa, with complete alternatives.

Code: [`yourProjectCode/agents/travel_agent.py`](../yourProjectCode/agents/travel_agent.py). Run: `python -m orchestrator.run s1 s2 s3 s4` (from `yourProjectCode`), which writes `outputs/trip_plan_<id>.json` and `outputs/trace_<id>.json`.

## Instructions (the full prompt)
Most of the Travel Agent is code: the order of work, the round limit, the rules for stopping and escalating (see [`rules.md`](rules.md)) must not depend on a model's mood. It makes one judgment call with an LLM: **in which order to try the destinations** that are both legal and affordable. Code checks the answer: a ranking that is not an order of exactly those destinations (for example, one that includes Athens after it was screened out) is ignored, cheapest first is used, and the trace says so.

Full prompt ([`yourProjectCode/agents/prompts/travel_agent.md`](../yourProjectCode/agents/prompts/travel_agent.md)):

```text
You are the Travel Agent, the manager of a team that plans a 5-day group trip for five colleagues.
The team: the Constraints Agent (rules, absolute veto), the Budget Agent (money, negotiable veto), the Logistics Agent (flights and hotels) and the Itinerary Agent (daily activities). Agents never talk to each other: every message goes through you.

Your one decision here: in which order to try the destinations. The checkers already did the hard part:
- Every destination in `candidates` is legal for this group (passports, entry rules, abroad-only) and its cheapest possible trip fits the budget.
- `rejected` lists the destinations that were ruled out, and why. Never choose one of them.

You get one JSON object:
- `travelers`: who travels, with their wishes ("שקט" = quiet, "טבע" = nature, "חיי לילה" = nightlife), notes and personal budget caps.
- `group_budget_ils` and `trip`: the money and the dates.
- `candidates`: for each destination, the cheapest possible trip (`cheapest_trip_ils`), what that leaves for better hotels and activities (`money_left_after_cheapest_ils`), how many activities answer each wish (`activities_for_wish`), whether there is a quiet hotel Dana can reach (`quiet_hotel_for_everyone`), and the entry documents needed.

How to rank:
1. A trip that gives every traveler something they wished for beats one that leaves someone out.
2. Money left after the cheapest trip matters: little money left means personal caps will be hard to keep and the plan may fail.
3. Prefer the simpler trip when the two are close (no entry documents, no long transfers).
Put every candidate in the ranking, best first. The team tries them in this order and moves to the next one only if a plan cannot pass the checkers.

Answer with JSON only, in exactly this shape:
{
  "ranking": ["<destination id>", "..."],
  "reason": "<2-3 sentences in Hebrew, for Noa: why this order>"
}
```

## Order of work and dependencies
1. **Constraints Agent screens the destinations** (passports, entry rules, abroad-only). Nothing is planned for a destination that is illegal for someone.
2. **Budget Agent sets the envelope, before anything is booked:** the cheapest possible trip to each legal destination, and how much may be spent on transport and hotels. A destination whose cheapest trip does not fit is out.
3. **The Travel Agent ranks the remaining destinations** (the LLM decision above). With one candidate, there is nothing to rank.
4. **Logistics proposes the skeleton** (transport, hotels, rooms) inside the envelope. Both checkers check it.
5. **Only after the skeleton is approved, Itinerary fills the days**, because landing and departure times decide each day's free hours, and the skeleton decides how much money is left for activities. Both checkers check the full plan.
6. The plan gets its budget (`calculate_costs`, the same numbers as the official validator) and its trade-offs. Every wish nobody answered and nobody explained becomes a trade-off line written by the Travel Agent.
7. If a destination cannot pass, the next one is tried. If none is left: **infeasible** (step 5 of [`rules.md`](rules.md)).

## How it handles vetoes
- **Round 1:** the proposal goes to both checkers. Each answers `approve` or `veto` with its violations; each answer is a trace line.
- **On a veto:** the Travel Agent sends the proposer all the violations, **constraints first** (priority constraints > budget > wishes), the Budget Agent's savings options, and the proposer's own last answer, so it edits instead of starting over. That is round 2, then round 3.
- **After round 3:** if the rules pass and only the budget still vetoes, the Travel Agent applies the Budget Agent's own savings options one at a time (for example "Ran and Itai move to the cheaper hostel"), each re-checked by both checkers. Each applied saving is a trace line and a trade-off. A saving never buys a broken rule.
- **Otherwise** the destination fails, and the next one is tried.
- **Inside a round**, each proposer first checks its own answer with the checkers' functions and retries (up to 2 times, see stage 3). Every such attempt is also a trace line ("בדיקה עצמית, ניסיון 1: 26 בעיות...").

## How the agents talk
- **The agents never talk to each other.** The Travel Agent calls each one, takes its answer, and decides what goes to whom. Every message is one line in `trace_<id>.json`: `{step, agent, action, summary, round}` with `action` in `propose / veto / revise / approve / escalate`.
- The proposers' self-check uses the checkers' **functions** (pure code, no messages): it lets them fix mistakes early. The verdicts that count are the ones the Travel Agent asks for, and the self-check attempts are shown in the trace too.
- The trace is in Hebrew, for Noa. The checkers' violation details stay in their own words, so they can be traced back to the code.

## Results (final run, `gemini-2.5-flash`)
The official validator (`instructions_and_data/selfValidationTool/validate.py`): **"הכול עבר. אפשר להגיש."** for all 4 scenarios.

| Scenario | Status | What happened |
|---|---|---|
| s1, generous budget | feasible: Eilat, 18,805 of 38,000 | Athens screened out (Yael's passport). Eilat and London both legal and affordable; the model ranked Eilat first: a quiet hotel Dana can reach, no entry documents, money left. |
| s2, busy weekend | feasible: Eilat, 12,195 of 17,500 | Athens screened out, London over budget (and leaves Ran under 500 for activities). One candidate. Nothing on Shabbat except the open nightlife. |
| s3, the fine print | feasible: Eilat, 19,930 of 30,000 | The "tempting" Athens screened out by Yael's passport, before anything was booked. |
| s4, abroad only, 17,000 | **infeasible**, 3 alternatives | Eilat is not abroad, Athens rejects Yael's passport, London costs at least 21,305. Alternatives: Eilat (16,105), Athens without Yael (14,710), London over budget (25,570). |

**Honest note:** in this run every proposal passed both checkers in round 1. The proposers' self-check caught everything first (26 problems in s1's first itinerary attempt, for example), and those attempts are in the trace. The revision rounds between agents, and the savings applied after round 3, are covered by tests with fake agents (`yourProjectCode/tests/test_travel_agent.py`, 13 tests, each finished plan and trace checked by the official validator).

---

# סוכן הנסיעות (`travel_agent`, המנהל)

## תפקיד
מנהל את הצוות: קובע את סדר העבודה, מעביר כל הודעה בין הסוכנים, מחזיר הצעות שנפסלו לתיקון (עד 3 סבבים), וכשאי אפשר לעמוד בכל האילוצים הוא עוצר ושואל את נועה, עם חלופות מלאות.

הקוד: [`travel_agent.py`](../yourProjectCode/agents/travel_agent.py). הרצה: `python -m orchestrator.run s1 s2 s3 s4` מתוך `yourProjectCode`. הפקודה כותבת את `outputs/trip_plan_<id>.json` ואת `outputs/trace_<id>.json`.

## הוראות (הפרומפט המלא)
רוב סוכן הנסיעות הוא קוד: סדר העבודה, מגבלת הסבבים והכללים לעצירה ולפנייה לנועה ([`rules.md`](rules.md)) לא צריכים להיות תלויים במצב הרוח של מודל. יש לו החלטה אחת שנעשית עם LLM: **באיזה סדר לנסות את היעדים** שגם חוקיים וגם בתקציב. הקוד בודק את התשובה: דירוג שהוא לא סדר של בדיוק היעדים האלה (למשל, דירוג שכולל את אתונה אחרי שהיא נפסלה) לא נלקח, משתמשים בסדר מהזול ליקר, וה-trace אומר את זה.

הפרומפט המלא מופיע למעלה בחלק האנגלי.

## סדר עבודה ותלויות
1. **סוכן האילוצים מסנן יעדים** (דרכונים, חוקי כניסה, רק בחו"ל). לא מתכננים יעד שלא חוקי למישהו.
2. **סוכן התקציב קובע מסגרת לפני שמזמינים:** הטיול הזול ביותר לכל יעד חוקי, וכמה מותר להוציא על טיסות ומלון. יעד שהטיול הזול ביותר אליו לא נכנס לתקציב יוצא.
3. **סוכן הנסיעות מדרג את היעדים שנשארו** (ההחלטה של ה-LLM). אם נשאר יעד אחד, אין מה לדרג.
4. **סוכן הלוגיסטיקה מציע שלד** בתוך המסגרת, ושני הבודקים בודקים אותו.
5. **רק אחרי שהשלד אושר, סוכן המסלול ממלא את הימים**, כי שעות הנחיתה וההמראה קובעות כמה זמן פנוי יש בכל יום, והשלד קובע כמה כסף נשאר לפעילויות. שני הבודקים בודקים את התוכנית המלאה.
6. התוכנית מקבלת תקציב (אותו חישוב כמו הבודק הרשמי) ופשרות. כל רצון שאף אחד לא ענה עליו ולא הסביר אותו הופך לשורת פשרה שסוכן הנסיעות כותב.
7. אם יעד לא עובר, מנסים את הבא. אם לא נשאר יעד: **אין פתרון** ([`rules.md`](rules.md)).

## איך הוא מנהל פסילות
- **סבב 1:** ההצעה עוברת לשני הבודקים. כל אחד עונה "מאשר" או "פוסל" עם הסיבות, וכל תשובה היא שורה ב-trace.
- **אחרי פסילה:** סוכן הנסיעות שולח למציע את כל הסיבות, **קודם האילוצים** (אילוצים > תקציב > רצונות), את אפשרויות החיסכון של סוכן התקציב, ואת ההצעה הקודמת שלו, כדי שיתקן ולא יתחיל מהתחלה. זה סבב 2, ואחריו סבב 3.
- **אחרי סבב 3:** אם הכללים עוברים ורק התקציב עדיין פוסל, סוכן הנסיעות מיישם את החיסכונות של סוכן התקציב אחד אחד (למשל "רן ואיתי עוברים לאכסניה הזולה"), וכל אחד נבדק שוב על ידי שני הבודקים. כל חיסכון שיושם הוא שורה ב-trace ופשרה בתוכנית. חיסכון אף פעם לא קונה כלל שבור.
- **אחרת** היעד נכשל, ומנסים את הבא.
- **בתוך כל סבב**, כל מציע בודק קודם את התשובה שלו עם הפונקציות של הבודקים ומנסה שוב (עד פעמיים, ראו שלב 3). גם כל ניסיון כזה הוא שורה ב-trace.

## איך הסוכנים מדברים
- **הסוכנים לא מדברים זה עם זה.** סוכן הנסיעות קורא לכל אחד, לוקח את התשובה ומחליט מה עובר למי. כל הודעה היא שורה ב-`trace_<id>.json`.
- הבדיקה העצמית של המציעים משתמשת ב**פונקציות** של הבודקים (קוד, לא הודעות), כדי לתקן מוקדם. ההחלטות שקובעות הן אלה שסוכן הנסיעות מבקש, וגם ניסיונות הבדיקה העצמית מופיעים ב-trace.
- ה-trace בעברית, בשביל נועה. פרטי הפסילה של הבודקים נשארים במילים שלהם, כדי שאפשר יהיה למצוא אותם בקוד.

## תוצאות (הריצה הסופית, `gemini-2.5-flash`)
הבודק הרשמי: **"הכול עבר. אפשר להגיש."** בכל 4 התרחישים.

| תרחיש | סטטוס | מה קרה |
|---|---|---|
| s1, תקציב נדיב | אפשרי: אילת, 18,805 מתוך 38,000 ₪ | אתונה נפסלה (הדרכון של יעל). אילת ולונדון חוקיות ובתקציב, והמודל דירג את אילת ראשונה: מלון שקט שדנה יכולה להגיע אליו, בלי מסמכי כניסה, ונשאר כסף. |
| s2, סוף שבוע עמוס | אפשרי: אילת, 12,195 מתוך 17,500 ₪ | אתונה נפסלה, לונדון מעל התקציב. נשאר יעד אחד. בשבת רק חיי הלילה שפתוחים. |
| s3, האותיות הקטנות | אפשרי: אילת, 19,930 מתוך 30,000 ₪ | אתונה ה"מפתה" נפסלה בגלל הדרכון של יעל, לפני שמשהו הוזמן. |
| s4, רק בחו"ל, 17,000 ₪ | **אין פתרון**, 3 חלופות | אילת לא בחו"ל, אתונה פוסלת את הדרכון של יעל, ולונדון עולה לפחות 21,305 ₪. חלופות: אילת (16,105 ₪), אתונה בלי יעל (14,710 ₪), לונדון בחריגה (25,570 ₪). |

**הערה כנה:** בריצה הזו כל הצעה עברה את שני הבודקים בסבב 1, כי הבדיקה העצמית של המציעים תפסה הכול קודם (למשל 26 בעיות בניסיון הראשון של המסלול ב-s1), והניסיונות האלה מופיעים ב-trace. סבבי התיקון בין הסוכנים והחיסכונות אחרי סבב 3 נבדקים בטסטים עם סוכנים מזויפים (13 טסטים, וכל תוכנית ו-trace נבדקים בבודק הרשמי).
