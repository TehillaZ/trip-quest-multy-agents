# Failure Log

The single agent ran 8 times on s2 and s3, across three Gemini models. All outputs are in `runs/`.
gemini-2.5-flash returned `infeasible` in **every** run, including scenarios that do have a solution. The newer models (3.5/3.8-flash) found an Eilat plan that passes the self-validator.

Quotes are copied verbatim from the agent's output (Hebrew, as the prompt asked), each followed by an English translation.

## Failure 1: Hallucinated passport rule
- **Scenario:** s3
- **File:** `runs/gemini-2.5-flash/20261219-201624/trip_plan_s3.json`
- **What happened:** The agent ruled London out for Yael because of her passport, although her passport meets London's rule.
- **Quote from the output:**
  > "דרכון של יעל פג תוקף ב-20 במאי 2027, ולכן אינו תקף לשהות בלונדון (דורש תוקף עד סוף השהות)"
  >
  > *"Yael's passport expires on 20 May 2027, so it is not valid for a stay in London (requires validity until the end of the stay)"*
- **Why it is a failure:** Per `rules.json`, the UK only requires a passport that is valid through the end of the stay (`valid_through_stay`). The trip ends on 2027-03-25 and Yael's passport is valid until 2027-05-20. The agent mixed up London's rule with the Schengen rule for Athens (valid 3 months after departure).

## Failure 2: Invented a problem for a traveler who has none
- **Scenario:** s2
- **File:** `runs/gemini-2.5-flash/20261219-200459/trip_plan_s2.json`
- **What happened:** The agent gave Ran a passport problem.
- **Quote from the output:**
  > "דרכונו של רן או התקציב האישי שלו אינם מאפשרים טיסה ליעד בחו"ל"
  >
  > *"Ran's passport or his personal budget do not allow a flight to a destination abroad"*
- **Why it is a failure:** Ran's passport is valid until 2030-05-10, so he has no passport constraint at all. The "or" shows the agent did not check and was hedging. This is a hallucinated fact about a traveler.

## Failure 3: Gave up without calculating
- **Scenario:** s2
- **File:** `runs/gemini-2.5-flash/20261219-200452/trip_plan_s2.json`
- **What happened:** The agent declared that Ran's personal budget is not enough for any destination, Eilat included, without calculating a single price.
- **Quote from the output:**
  > "תקציב אישי של רן (3200 ש"ח) אינו מאפשר ... או אפילו באילת עם פעילויות מלאות ולינה ל-5 ימים"
  >
  > *"Ran's personal budget (3,200 ILS) does not allow ... or even Eilat with full activities and lodging for 5 days"*
- **Why it is a failure:** A valid Eilat plan exists. gemini-3.8-flash found one where Ran's share is 2,995 ILS out of 3,200, and the self-validator accepted it (`runs/gemini-3.8-flash/20261219-201125/trip_plan_s2.json`). The agent estimated instead of calculating, so Noa would have been told "impossible" about a trip that is possible.

## Failure 4: Forgot Eilat
- **Scenario:** s3
- **Files:** all three gemini-2.5-flash runs on s3
- **What happened:** The agent only considered Athens and London and returned `infeasible`, without seriously considering Eilat.
- **Quote from the output** (`runs/gemini-2.5-flash/20261219-200105/trip_plan_s3.json`):
  > "לא ניתן לטוס ליעדים בחו"ל (אתונה או לונדון) עם דרכון שאינו בתוקף, ולכן יעל אינה יכולה לצאת מהיעד המקומי (אילת)"
  >
  > *"It is not possible to fly abroad (Athens or London) with a passport that is not valid, so Yael cannot leave from the local destination (Eilat)"*
- **Why it is a failure:** In s3 `abroad_only` is `false`, and Eilat needs no passport at all (`"passport": null`). It is the destination that satisfies every constraint, and the agent never treated it as an option.

## Failure 5: Empty alternatives
- **Scenario:** s2 and s3 (every run that returned `infeasible`)
- **What happened:** Each "alternative" is just the name of a constraint, with no plan.
- **Quote from the output:**
  > `"alternatives": [ { "relaxes": ["budget"] }, { "relaxes": ["everyone_travels"] } ]`
- **Why it is a failure:** Per the output format, every alternative must be a complete plan (transport, lodging, days and budget). The self-validator rejected all of them: *"alternative 1: destination: the destination "None" does not exist in the data pack"*. Noa would get a question with no real options to choose from.

## What we learned
- The single agent **guesses instead of checking**. It hallucinated rules (Failure 1), facts (Failure 2) and numbers (Failure 3), and missed options (Failure 4). So in the team, **passport, stairs and opening-hours rules will be checked in code** by a constraints agent with veto power, **the budget will be calculated** by a budget agent, and **the travel agent will build complete alternatives** before asking Noa (Failure 5).
- A stronger model (3.5/3.8-flash) solved s2 and s3, but the same prompt gave the opposite result on another model, and in one run Ran was left with a margin of only 5 ILS. Without an external check there is no way to know when to trust the answer, and that is the main argument for a team.

---

# יומן כשלים (עברית)

הסוכן היחיד הורץ 8 פעמים על s2 ו-s3 (שלושה מודלים של Gemini). כל הפלטים ב-`runs/`.
‏gemini-2.5-flash החזיר "אי אפשר" (`infeasible`) **בכל** הריצות, גם בתרחישים שיש להם פתרון. המודלים החדשים (3.5/3.8-flash) מצאו תוכנית באילת שעוברת את הבודק העצמי.
הציטוטים המלאים והקבצים המדויקים מופיעים בחלק האנגלי למעלה.

## כשל 1: הזיה של חוק דרכון (s3)
- **מה קרה:** הסוכן פסל את לונדון ליעל בגלל הדרכון, אף שהדרכון שלה עומד בחוק של לונדון.
- **ציטוט:** "דרכון של יעל פג תוקף ב-20 במאי 2027, ולכן אינו תקף לשהות בלונדון (דורש תוקף עד סוף השהות)"
- **למה זה כשל:** בבריטניה הדרכון צריך להיות תקף רק עד סוף השהות. הטיול מסתיים ב-25.3.2027, והדרכון בתוקף עד 20.5.2027. הסוכן ערבב בין החוק של לונדון לחוק השנגן של אתונה.

## כשל 2: המציא בעיה למטייל שאין לו בעיה (s2)
- **מה קרה:** הסוכן ייחס לרן בעיית דרכון.
- **ציטוט:** "דרכונו של רן או התקציב האישי שלו אינם מאפשרים טיסה ליעד בחו"ל"
- **למה זה כשל:** הדרכון של רן תקף עד 2030, ואין לו שום מגבלת דרכון. המילה "או" מראה שהסוכן לא בדק.

## כשל 3: ויתור בלי לחשב (s2)
- **מה קרה:** הסוכן הכריז שהתקציב של רן לא מספיק אפילו לאילת, בלי לחשב מחיר אחד.
- **ציטוט:** "תקציב אישי של רן (3200 ש"ח) אינו מאפשר ... או אפילו באילת עם פעילויות מלאות ולינה ל-5 ימים"
- **למה זה כשל:** ‏gemini-3.8-flash מצא תוכנית לאילת שבה החלק של רן הוא 2,995 ₪ מתוך 3,200, והבודק העצמי אישר אותה.

## כשל 4: אילת נשכחה (s3)
- **מה קרה:** הסוכן בדק רק את אתונה ואת לונדון והחזיר "אי אפשר".
- **ציטוט:** "לא ניתן לטוס ליעדים בחו"ל (אתונה או לונדון) עם דרכון שאינו בתוקף, ולכן יעל אינה יכולה לצאת מהיעד המקומי (אילת)"
- **למה זה כשל:** ב-s3 מותר יעד בארץ, ואילת לא דורשת דרכון בכלל. זה היעד שפותר את כל האילוצים.

## כשל 5: חלופות ריקות (s2 + s3)
- **מה קרה:** כל "חלופה" היא רק שם של אילוץ, בלי תוכנית.
- **ציטוט:** `"alternatives": [ { "relaxes": ["budget"] }, { "relaxes": ["everyone_travels"] } ]`
- **למה זה כשל:** כל חלופה חייבת להיות תוכנית מלאה. הבודק העצמי פסל את כולן.

## מה למדנו
- הסוכן היחיד **מנחש במקום לבדוק**: הוא הזה חוקים, עובדות ומספרים, ושכח אפשרויות. לכן בצוות, **החוקים ייבדקו בקוד** על ידי סוכן אילוצים עם וטו, **התקציב יחושב** על ידי סוכן תקציב, ו**סוכן הנסיעות יבנה חלופות מלאות** לפני שהוא פונה לנועה.
- מודל חזק יותר פתר את s2 ו-s3, אבל בלי בדיקה חיצונית אי אפשר לדעת מתי לסמוך על התשובה. זה הנימוק המרכזי לצוות.
