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
Put EVERY candidate in the ranking, best first, even one you would not choose: `ranking` has exactly as many ids as `candidates`. The team tries them in this order and moves to the next one only if a plan cannot pass the checkers.

Answer with JSON only, in exactly this shape:
{
  "ranking": ["<destination id>", "..."],
  "reason": "<2-3 sentences in English: why this order>"
}
```

## Order of work and dependencies
1. **Constraints Agent screens the destinations** (passports, entry rules, abroad-only). Nothing is planned for a destination that is illegal for someone.
2. **Budget Agent sets the envelope, before anything is booked:** the cheapest possible trip to each legal destination, and how much may be spent on transport and hotels. A destination whose cheapest trip does not fit is out.
3. **The Travel Agent ranks the remaining destinations** (the LLM decision above). With one candidate, there is nothing to rank.
4. **Logistics proposes the skeleton** (transport, hotels, rooms) inside the envelope. Both checkers check it.
5. **Only after the skeleton is approved, Itinerary fills the days**, because landing and departure times decide each day's free hours, and the skeleton decides how much money is left for activities. Both checkers check the full plan.
6. The plan gets its budget (`calculate_costs`, the same numbers as the official validator) and its trade-offs. The trade-offs are written by code from the final plan ([`common/tradeoffs.py`](../yourProjectCode/common/tradeoffs.py)): missed wishes, who cannot join an activity and why (stairs, diet, money), and empty days. The models' own trade-offs are not used, because reading the plans by hand showed that some were not true ("Ran was taken out of an activity" that he was in).
7. If a destination cannot pass, the next one is tried. If none is left: **infeasible** (step 5 of [`rules.md`](rules.md)).

## How it handles vetoes
- **Round 1:** the proposal goes to both checkers. Each answers `approve` or `veto` with its violations; each answer is a trace line.
- **On a veto:** the Travel Agent sends the proposer all the violations, **constraints first** (priority constraints > budget > wishes), the Budget Agent's savings options, and the proposer's own last answer, so it edits instead of starting over. That is round 2, then round 3.
- **After round 3:** if the rules pass and only the budget still vetoes, the Travel Agent applies the Budget Agent's own savings options one at a time (for example "Ran and Itai move to the cheaper hostel"), each re-checked by both checkers. Each applied saving is a trace line and a trade-off. A saving never buys a broken rule, and a saving that costs someone a wish (Noa to a hotel that is not quiet) is tried only after the ones that cost nobody anything.
- **Otherwise** the destination fails, and the next one is tried.
- **Inside a round**, each proposer first checks its own answer with the checkers' functions and retries (up to 2 times, see stage 3). Every such attempt is also a trace line ("Days, self-check, attempt 1: 26 problems, fixing and trying again...").
- **Before the checkers see a daily plan**, the Travel Agent removes repeated visits by code: the same person in the same activity twice keeps only the first (meals may repeat). Removing a person from an activity cannot break a rule and only saves money, so the checkers then judge the tidy plan, and no saving is spent on money a repeat was wasting. It also removes an activity with nobody in it. It is a trace line ("Tidies the days before checking...").

## How the agents talk
- **The agents never talk to each other.** The Travel Agent calls each one, takes its answer, and decides what goes to whom. Every message is one line in `trace_<id>.json`: `{step, agent, action, summary, round}` with `action` in `propose / veto / revise / approve / escalate`.
- The proposers' self-check uses the checkers' **functions** (pure code, no messages): it lets them fix mistakes early. The verdicts that count are the ones the Travel Agent asks for, and the self-check attempts are shown in the trace too.
- **The trace is in English**, with no mixed languages, and the checkers' violation details stay in their own words, so they can be traced back to the code. What Noa reads in the plan is in Hebrew: the question for her, the alternatives' summaries and the trade-offs.

## Results (final run, `gemini-2.5-flash`)
The official validator (`instructions_and_data/selfValidationTool/validate.py`): **"הכול עבר. אפשר להגיש."** for all 4 scenarios. Files: [`outputs/`](../outputs/).

| Scenario | Status | What happened |
|---|---|---|
| s1, generous budget | feasible: Eilat, 15,555 of 38,000 | Athens screened out (Yael's passport). Eilat and London both legal and affordable; the model ranked Eilat first: a quiet hotel Dana can reach, no entry documents, money left. |
| s2, busy weekend | feasible: Eilat, 15,875 of 17,500 | Athens screened out, London over budget (the cheapest trip is 21,305, and Ran's share alone leaves no money for activities). The Itinerary Agent's self-check caught Ran 15 ILS over his cap and a sunset cruise planned for the morning before the checkers saw them; approved in round 1. |
| s3, the fine print | feasible: Eilat, 21,605 of 30,000 | The "tempting" Athens screened out by Yael's passport, before anything was booked. |
| s4, abroad only, 17,000 | **infeasible**, 3 alternatives | Eilat is not abroad, Athens rejects Yael's passport, London costs at least 21,305. Alternatives: Eilat (16,575), Athens without Yael (14,780), London over budget (26,650). |

### Is it stable? (3 runs per scenario)
The LLM answers differently each time, so one good run could be luck. [`orchestrator/stability.py`](../yourProjectCode/orchestrator/stability.py) ran each scenario 3 more times and checked every run with the official validator ([`stability/`](stability/)):

| Scenario | Passed the official validator | Status | Destination / alternatives | Total (ILS) | Planning vetoes | Max round | Seconds |
|---|---|---|---|---|---|---|---|
| s1 | 3/3 | feasible | ETH | 16,575–17,925 | 0, 0, 0 | 1 | 38 |
| s2 | 3/3 | feasible | ETH | 14,225–16,225 | 1, 0, 0 | 2 | 35 |
| s3 | 3/3 | feasible | ETH | 18,525–20,205 | 0, 0, 0 | 1 | 50 |
| s4 | 3/3 | infeasible | ETH/ATH, ETH/ATH/LON | - | 1, 1, 2 | 3 | 112 |

**12 of 12 runs passed**, always the same status and destination. One s4 run lost its London alternative when Gemini answered "503 high demand" four times in a row (it still had 2 alternatives). Since then the Travel Agent waits 30 seconds and asks once more before it gives up on a call.

### Demo: the veto loop without the self-check
With the self-check on, most mistakes are fixed inside the proposer, so the trace shows few vetoes between agents. To show the loop itself, `python -m orchestrator.run --no-self-check` runs the same team with each proposer sending its first answer. The checkers then catch real mistakes, and the proposers fix them in rounds 2–3. Files: [`demo_no_self_check/`](demo_no_self_check/), all 4 pass the official validator. From that run (s4, alternatives):
- **Constraints veto:** in the London alternative, two activities at the same time on 2027-03-08, fixed in round 2.
- **Budget vetoes:** the London skeleton leaving too little for activities, sent back to Logistics and fixed in round 2; then the London days 40 ILS over the relaxed group budget and Ran 130 over his relaxed cap, fixed in round 2; the Eilat alternative 5 ILS over the group budget (17,005 of 17,000), fixed in round 2.

The savings applied after round 3 are also covered by tests with fake agents ([`tests/test_travel_agent.py`](../yourProjectCode/tests/test_travel_agent.py), each finished plan and trace checked by the official validator).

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
6. התוכנית מקבלת תקציב (אותו חישוב כמו הבודק הרשמי) ופשרות. את הפשרות כותב קוד מתוך התוכנית הסופית ([`common/tradeoffs.py`](../yourProjectCode/common/tradeoffs.py)): רצונות שלא נענו, מי לא יכול להשתתף בפעילות ולמה (מדרגות, תזונה, כסף), וימים ריקים. הפשרות שהמודלים כתבו לא בשימוש, כי קריאה ידנית של התוכניות הראתה שחלקן לא נכונות ("רן הוצא מפעילות" שהוא משתתף בה).
7. אם יעד לא עובר, מנסים את הבא. אם לא נשאר יעד: **אין פתרון** ([`rules.md`](rules.md)).

## איך הוא מנהל פסילות
- **סבב 1:** ההצעה עוברת לשני הבודקים. כל אחד עונה "מאשר" או "פוסל" עם הסיבות, וכל תשובה היא שורה ב-trace.
- **אחרי פסילה:** סוכן הנסיעות שולח למציע את כל הסיבות, **קודם האילוצים** (אילוצים > תקציב > רצונות), את אפשרויות החיסכון של סוכן התקציב, ואת ההצעה הקודמת שלו, כדי שיתקן ולא יתחיל מהתחלה. זה סבב 2, ואחריו סבב 3.
- **אחרי סבב 3:** אם הכללים עוברים ורק התקציב עדיין פוסל, סוכן הנסיעות מיישם את החיסכונות של סוכן התקציב אחד אחד (למשל "רן ואיתי עוברים לאכסניה הזולה"), וכל אחד נבדק שוב על ידי שני הבודקים. כל חיסכון שיושם הוא שורה ב-trace ופשרה בתוכנית. חיסכון אף פעם לא קונה כלל שבור, וחיסכון שעולה למישהו ברצון שלו (נועה במלון לא שקט) נוסה רק אחרי החיסכונות שלא עולים לאף אחד כלום.
- **אחרת** היעד נכשל, ומנסים את הבא.
- **בתוך כל סבב**, כל מציע בודק קודם את התשובה שלו עם הפונקציות של הבודקים ומנסה שוב (עד פעמיים, ראו שלב 3). גם כל ניסיון כזה הוא שורה ב-trace.
- **לפני שהבודקים רואים תוכנית יומית**, סוכן הנסיעות מוריד בקוד ביקורים חוזרים: אם אותו אדם באותה פעילות פעמיים, נשאר רק הביקור הראשון (ארוחות מותר לחזור). הורדת אדם מפעילות לא יכולה לשבור חוק והיא רק חוסכת כסף, לכן הבודקים בודקים את התוכנית הנקייה, ולא מבזבזים חיסכון על כסף שהלך על חזרה. הוא מוריד גם פעילות שאף אחד לא רשום אליה. גם זו שורה ב-trace.

## איך הסוכנים מדברים
- **הסוכנים לא מדברים זה עם זה.** סוכן הנסיעות קורא לכל אחד, לוקח את התשובה ומחליט מה עובר למי. כל הודעה היא שורה ב-`trace_<id>.json`.
- הבדיקה העצמית של המציעים משתמשת ב**פונקציות** של הבודקים (קוד, לא הודעות), כדי לתקן מוקדם. ההחלטות שקובעות הן אלה שסוכן הנסיעות מבקש, וגם ניסיונות הבדיקה העצמית מופיעים ב-trace.
- **ה-trace באנגלית**, בלי ערבוב שפות, ופרטי הפסילה של הבודקים נשארים במילים שלהם, כדי שאפשר יהיה למצוא אותם בקוד. מה שנועה קוראת בתוכנית כתוב בעברית: השאלה אליה, הסיכומים של החלופות והפשרות.

## תוצאות (הריצה הסופית, `gemini-2.5-flash`)
הבודק הרשמי: **"הכול עבר. אפשר להגיש."** בכל 4 התרחישים. הקבצים: [`outputs/`](../outputs/).

| תרחיש | סטטוס | מה קרה |
|---|---|---|
| s1, תקציב נדיב | אפשרי: אילת, 15,555 מתוך 38,000 ₪ | אתונה נפסלה (הדרכון של יעל). אילת ולונדון חוקיות ובתקציב, והמודל דירג את אילת ראשונה: מלון שקט שדנה יכולה להגיע אליו, בלי מסמכי כניסה, ונשאר כסף. |
| s2, סוף שבוע עמוס | אפשרי: אילת, 15,875 מתוך 17,500 ₪ | אתונה נפסלה, לונדון מעל התקציב (הטיול הזול ביותר עולה 21,305 ₪, והחלק של רן לבד לא משאיר כסף לפעילויות). הבדיקה העצמית של סוכן המסלול תפסה חריגה של 15 ₪ מהתקרה של רן ושייט שקיעה שתוכנן לבוקר, לפני שהבודקים ראו אותם. אושר בסבב 1. |
| s3, האותיות הקטנות | אפשרי: אילת, 21,605 מתוך 30,000 ₪ | אתונה ה"מפתה" נפסלה בגלל הדרכון של יעל, לפני שמשהו הוזמן. |
| s4, רק בחו"ל, 17,000 ₪ | **אין פתרון**, 3 חלופות | אילת לא בחו"ל, אתונה פוסלת את הדרכון של יעל, ולונדון עולה לפחות 21,305 ₪. חלופות: אילת (16,575 ₪), אתונה בלי יעל (14,780 ₪), לונדון בחריגה (26,650 ₪). |

### האם זה יציב? (3 ריצות לכל תרחיש)
ה-LLM עונה אחרת בכל פעם, אז ריצה טובה אחת יכולה להיות מזל. [`orchestrator/stability.py`](../yourProjectCode/orchestrator/stability.py) הריץ כל תרחיש עוד 3 פעמים ובדק כל ריצה בבודק הרשמי (הטבלה למעלה בחלק האנגלי, והקבצים ב-[`stability/`](stability/)).

**12 מתוך 12 ריצות עברו**, תמיד עם אותו סטטוס ואותו יעד. בריצה אחת של s4 חלופת לונדון נפלה, כי Gemini ענה "503 עומס" ארבע פעמים ברצף (נשארו 2 חלופות). מאז, סוכן הנסיעות מחכה 30 שניות ומנסה פעם נוספת לפני שהוא מוותר על קריאה.

### הדגמה: לולאת הפסילות בלי הבדיקה העצמית
כשהבדיקה העצמית פועלת, רוב הטעויות מתוקנות בתוך המציע, ולכן ב-trace רואים מעט פסילות בין סוכנים. כדי להראות את הלולאה עצמה, `python -m orchestrator.run --no-self-check` מריץ את אותו צוות, וכל מציע שולח את התשובה הראשונה שלו. הבודקים תופסים טעויות אמיתיות, והמציעים מתקנים בסבבים 2–3. הקבצים: [`demo_no_self_check/`](demo_no_self_check/), וכל 4 עוברים את הבודק הרשמי. מהריצה הזו (s4, החלופות):
- **פסילה של סוכן האילוצים:** בחלופת לונדון, שתי פעילויות באותו זמן ב-2027-03-08. תוקן בסבב 2.
- **פסילות של סוכן התקציב:** שלד לונדון שהשאיר מעט מדי לפעילויות, הוחזר לסוכן הלוגיסטיקה ותוקן בסבב 2; אחר כך הימים בלונדון חרגו ב-40 ₪ מהתקציב הקבוצתי המוגדל ורן ב-130 ₪ מהתקרה המוגדלת שלו, ותוקן בסבב 2; חלופת אילת חרגה ב-5 ₪ מתקציב הקבוצה (17,005 מתוך 17,000), ותוקן בסבב 2.

גם החיסכונות אחרי סבב 3 נבדקים בטסטים עם סוכנים מזויפים (וכל תוכנית ו-trace נבדקים בבודק הרשמי).
