# Stop, veto and escalation rules

## Round limit
**At most 3 rounds per proposal**: the skeleton (Logistics) has its own 3 rounds, and then the days (Itinerary) have their own 3. Round 1 is the first proposal; rounds 2 and 3 are revisions after a veto. No trace line has a round above 3 (the official validator checks this). After round 3 the Travel Agent may only apply the Budget Agent's savings (below), still in round 3.

## When the plan is ready (`feasible`)
All of these, for one destination:
1. The Constraints Agent screened the destination in (passports, entry rules, abroad-only).
2. The Budget Agent's envelope says the cheapest trip there fits the group budget and every personal cap, with money left for activities.
3. The skeleton and then the full plan were **approved by both checkers** (the Constraints Agent's `check_plan` and the Budget Agent's `check_budget`). No veto is open.
4. `budget.total` is the Budget Agent's calculation (the same numbers as the official validator).
5. Every wish that was not met is in `tradeoffs`, with what was decided and why. Code writes these lines from the final plan, so they are always true to it. Every saving it applied is there too.

## When it stops and asks Noa (`infeasible`)
When no destination can reach "feasible":
- every destination was screened out (passport, abroad-only, not allowed), or
- its cheapest trip does not fit the budget, or
- its plan could not pass both checkers in 3 rounds, even after the Budget Agent's savings.

It returns:
- `violated_constraints`: every reason (for example "the cheapest trip to London costs 21,305 ILS, over the budget of 17,000 ILS").
- `alternatives`: 2 or 3 **complete plans**, each with `relaxes`. Each one comes from the Budget Agent's `relaxation_prices` (fewest compromises first, then cheapest), is planned by the same pipeline (Logistics, Itinerary, both checkers, up to 3 rounds), and is checked against the original rules with only its relaxes allowed. Each has a `summary` in Hebrew with its price and what it gives up.
- `question_for_human`: one question for Noa, listing the alternatives.
- A last trace line with `action: escalate`.

## What it does not do
- **No silent compromise.** Every veto, every revision, every self-check attempt and every applied saving is a trace line. Every unmet wish is a trade-off.
- **It never overrides a veto**, and never returns `feasible` while one is open.
- **It does not invent a solution.** It never picks a flight, hotel or activity itself. The only changes it makes are deterministic: the Budget Agent's own savings options after round 3, each re-checked by both checkers, and removing repeated visits before the checkers see a daily plan.
- **A saving never buys a broken rule:** constraints first, then budget, then wishes.
- **It never offers an alternative that ignores a passport rule** (`relaxes: passport`). The format allows it, but in practice Yael would not be allowed to board. Instead, the alternative where she stays home (`everyone_travels`) is offered, and Noa decides.
- It does not trust the model's ranking blindly: a ranking that names a screened-out destination is ignored, and the trace says so.

---

# כללי עצירה, פסילה ופנייה לאדם

## מגבלת סבבים
**לכל היותר 3 סבבים לכל הצעה:** לשלד (לוגיסטיקה) יש 3 סבבים משלו, ואחר כך לימים (מסלול) יש 3 משלהם. סבב 1 הוא ההצעה הראשונה, וסבבים 2 ו-3 הם תיקונים אחרי פסילה. אף שורה ב-trace לא עוברת סבב 3 (הבודק הרשמי בודק את זה). אחרי סבב 3 סוכן הנסיעות רשאי רק ליישם את החיסכונות של סוכן התקציב (למטה), עדיין בסבב 3.

## מתי התוכנית מוכנה (`feasible`)
כל אלה, ליעד אחד:
1. סוכן האילוצים אישר את היעד (דרכונים, חוקי כניסה, רק בחו"ל).
2. לפי מסגרת סוכן התקציב, הטיול הזול ביותר ליעד נכנס לתקציב הקבוצה ולכל תקרה אישית, ונשאר כסף לפעילויות.
3. השלד ואחריו התוכנית המלאה **אושרו על ידי שני הבודקים**, ואין פסילה פתוחה.
4. `budget.total` הוא החישוב של סוכן התקציב (אותם מספרים כמו הבודק הרשמי).
5. כל רצון שלא נענה מופיע ב-`tradeoffs`, עם מה הוחלט ולמה. קוד כותב את השורות האלה מתוך התוכנית הסופית, ולכן הן תמיד תואמות לה. גם כל חיסכון שהוא יישם מופיע שם.

## מתי עוצרים ופונים לנועה (`infeasible`)
כשאף יעד לא מגיע ל"אפשרי":
- כל היעדים נפסלו (דרכון, רק בחו"ל, לא מותר), או
- הטיול הזול ביותר לא נכנס לתקציב, או
- התוכנית לא עברה את שני הבודקים ב-3 סבבים, גם אחרי החיסכונות של סוכן התקציב.

מה הוא מחזיר:
- `violated_constraints`: כל הסיבות (באנגלית, כמו ה-trace).
- `alternatives`: 2 או 3 **תוכניות מלאות**, כל אחת עם `relaxes`. כל חלופה מגיעה מ-`relaxation_prices` של סוכן התקציב (קודם הכי מעט פשרות, אחר כך הכי זול), נבנית באותו תהליך (לוגיסטיקה, מסלול, שני הבודקים, עד 3 סבבים), ונבדקת מול החוקים המקוריים כשרק הפשרה שלה מותרת. לכל חלופה יש `summary` בעברית עם המחיר ועם מה שמוותרים עליו.
- `question_for_human`: שאלה אחת לנועה, עם החלופות.
- שורה אחרונה ב-trace עם `action: escalate`.

## מה הוא לא עושה
- **לא מתפשר בשקט.** כל פסילה, כל תיקון, כל ניסיון של בדיקה עצמית וכל חיסכון שיושם הם שורה ב-trace. כל רצון שלא נענה הוא פשרה.
- **לא עוקף וטו**, ולא מחזיר `feasible` כשיש פסילה פתוחה.
- **לא ממציא פתרון.** הוא לא בוחר בעצמו טיסה, מלון או פעילות. השינויים היחידים שהוא עושה הם בקוד: החיסכונות של סוכן התקציב אחרי סבב 3, וכל אחד נבדק שוב בשני הבודקים, והורדת ביקורים חוזרים לפני שהבודקים רואים תוכנית יומית.
- **חיסכון אף פעם לא קונה כלל שבור:** קודם אילוצים, אחר כך תקציב, ובסוף רצונות.
- **לא מציע חלופה שמתעלמת מכלל דרכון** (`relaxes: passport`). הפורמט מאפשר את זה, אבל בפועל לא היו נותנים ליעל לעלות לטיסה. במקום זה מוצעת החלופה שבה היא נשארת בבית (`everyone_travels`), ונועה מחליטה.
- לא סומך על הדירוג של המודל בעיניים עצומות: דירוג שכולל יעד שנפסל לא נלקח, וה-trace אומר את זה.
