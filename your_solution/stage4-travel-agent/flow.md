# Flow diagram

Every arrow between agents goes through the Travel Agent. Each message is one line in the trace.

```mermaid
flowchart TD
    S[Scenario] --> TA0[Travel Agent: open the task]
    TA0 --> C1[Constraints: screen destinations<br/>passport, entry rules, abroad only]
    C1 --> B1[Budget: envelope before booking<br/>cheapest trip per destination]
    B1 --> Q1{Any destination legal<br/>and affordable?}
    Q1 -->|yes| R[Travel Agent: rank destinations - LLM, checked by code]
    R --> L[Logistics: propose skeleton<br/>self-check with the checkers' functions]
    L --> V1{Constraints + Budget<br/>both approve?}
    V1 -->|veto, round < 3| F1[Travel Agent: send all violations back<br/>constraints first + savings options]
    F1 --> L
    V1 -->|yes| I[Itinerary: fill the days<br/>self-check with the checkers' functions]
    I --> T[Travel Agent: remove repeated visits<br/>same person, same activity twice]
    T --> V2{Constraints + Budget<br/>both approve?}
    V2 -->|veto, round < 3| F2[Travel Agent: send violations back]
    F2 --> I
    V1 -->|veto after round 3| SV{Only the budget?}
    V2 -->|veto after round 3| SV
    SV -->|yes| AP[Travel Agent: apply the Budget Agent's savings,<br/>harmless ones first, each re-checked by both checkers]
    AP -->|approved| OK
    SV -->|no, or savings ran out| NX{Another destination?}
    AP -->|not enough| NX
    NX -->|yes| L
    V2 -->|yes| OK[trip_plan feasible<br/>budget + trade-offs, missed wishes explained]
    Q1 -->|no| ALT
    NX -->|no| ALT[Build 2-3 complete alternatives<br/>same pipeline, each with relaxes<br/>never ignoring a passport]
    ALT --> H[trip_plan infeasible<br/>violated_constraints + alternatives<br/>+ one question for Noa - escalate]
```

---

# תרשים זרימה

כל חץ בין סוכנים עובר דרך סוכן הנסיעות, וכל הודעה היא שורה ב-trace.

```mermaid
flowchart TD
    S[תרחיש] --> TA0[סוכן הנסיעות: פותח משימה]
    TA0 --> C1[אילוצים: סינון יעדים<br/>דרכון, חוקי כניסה, רק בחו״ל]
    C1 --> B1[תקציב: מסגרת לפני הזמנה<br/>הטיול הזול ביותר לכל יעד]
    B1 --> Q1{יש יעד חוקי<br/>שנכנס לתקציב?}
    Q1 -->|כן| R[סוכן הנסיעות: מדרג יעדים - LLM, הקוד בודק]
    R --> L[לוגיסטיקה: מציע שלד<br/>בדיקה עצמית עם פונקציות הבודקים]
    L --> V1{אילוצים + תקציב<br/>שניהם מאשרים?}
    V1 -->|פסילה, סבב קטן מ-3| F1[סוכן הנסיעות: מחזיר את כל הסיבות<br/>קודם אילוצים + אפשרויות חיסכון]
    F1 --> L
    V1 -->|כן| I[מסלול: ממלא את הימים<br/>בדיקה עצמית עם פונקציות הבודקים]
    I --> T[סוכן הנסיעות: מוריד ביקורים חוזרים<br/>אותו אדם באותה פעילות פעמיים]
    T --> V2{אילוצים + תקציב<br/>שניהם מאשרים?}
    V2 -->|פסילה, סבב קטן מ-3| F2[סוכן הנסיעות: מחזיר את הסיבות]
    F2 --> I
    V1 -->|פסילה אחרי סבב 3| SV{רק התקציב?}
    V2 -->|פסילה אחרי סבב 3| SV
    SV -->|כן| AP[סוכן הנסיעות: מיישם חיסכונות של סוכן התקציב,<br/>קודם אלה שלא פוגעים באף אחד, כל אחד נבדק שוב]
    AP -->|אושר| OK
    SV -->|לא, או שנגמרו החיסכונות| NX{יש יעד נוסף?}
    AP -->|לא מספיק| NX
    NX -->|כן| L
    V2 -->|כן| OK[trip_plan אפשרי<br/>תקציב + פשרות, רצונות שלא נענו מוסברים]
    Q1 -->|לא| ALT
    NX -->|לא| ALT[בונה 2-3 חלופות מלאות<br/>אותו תהליך, כל אחת עם relaxes<br/>אף פעם לא התעלמות מדרכון]
    ALT --> H[trip_plan לא אפשרי<br/>violated_constraints + חלופות<br/>+ שאלה אחת לנועה - escalate]
```
