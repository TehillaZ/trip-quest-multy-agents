# Team Diagram

![The trip planning team](team-diagram.svg)

## How to read it
- 🧭 **Travel Agent** is the manager in the middle. It is the only one that talks to everyone.
- 🟥 **Checkers (left)** can say **NO** (veto) to a proposal:
  - 💰 **Budget Agent**: "Is it too expensive?" If yes, it also says where to save.
  - ⚖️ **Constraints Agent**: "Does it break a rule?" (passport, stairs, vegetarian food, opening hours). Its NO is final.
- 🟩 **Proposers (right)** only suggest. They can never say no:
  - ✈️ **Logistics Agent**: where to go, which flights, which hotel, who shares a room.
  - 🗓️ **Itinerary Agent**: what everyone does each day.

## The order of work, step by step

```mermaid
flowchart TD
    A["📄 1. Read the scenario"] --> B["⚖️ 2. Which destinations are allowed?<br/>(passports, documents)"]
    B --> C["💰 3. How much money is there<br/>for each part of the trip?"]
    C --> D["✈️ 4. Suggest flights + hotel"]
    D --> E{"💰 ⚖️ Both checkers OK?"}
    E -- "No: fix it (up to 3 times)" --> D
    E -- "Yes" --> F["🗓️ 5. Suggest the daily plan"]
    F --> G{"💰 ⚖️ Both checkers OK?"}
    G -- "No: fix it (up to 3 times)" --> F
    G -- "Yes" --> H["✅ 6. Trip plan is ready"]
    E -- "Still no after 3 tries" --> Q["❓ Stop and ask Noa<br/>(2 full alternatives)"]
    G -- "Still no after 3 tries" --> Q
```

**When both checkers say NO at the same time** (for example, Budget: "take the cheap hotel", Constraints: "the cheap hotel has 24 stairs, Dana can't"), the Travel Agent decides by a fixed order: **rules first, then money, then wishes.**

---

# דיאגרמת הצוות (עברית)

התמונה למעלה מציגה את כל הצוות.

## איך קוראים אותה
- 🧭 **סוכן הנסיעות** הוא המנהל שבמרכז, והיחיד שמדבר עם כולם.
- 🟥 **הבודקים (משמאל)** יכולים להגיד **לא** (וטו) להצעה:
  - 💰 **סוכן התקציב**: "זה יקר מדי?" אם כן, הוא גם אומר איפה לחסוך.
  - ⚖️ **סוכן האילוצים**: "זה שובר חוק?" (דרכון, מדרגות, אוכל צמחוני, שעות פתיחה). ה"לא" שלו סופי.
- 🟩 **המציעים (מימין)** רק מציעים, והם אף פעם לא פוסלים:
  - ✈️ **סוכן הלוגיסטיקה**: לאן נוסעים, באיזו טיסה, איזה מלון ומי ישן עם מי.
  - 🗓️ **סוכן המסלול**: מה כל אחד עושה בכל יום.

## סדר העבודה, צעד אחר צעד
1. 📄 **קוראים את התרחיש.**
2. ⚖️ **לאילו יעדים מותר לנסוע?** סוכן האילוצים בודק דרכונים ומסמכים.
3. 💰 **כמה כסף יש לכל חלק בטיול?** סוכן התקציב קובע מסגרת, לפני שמזמינים משהו.
4. ✈️ **הצעה לטיסות ומלון.** שני הבודקים בודקים. אם אחד מהם אומר "לא", ההצעה חוזרת לתיקון, עד 3 פעמים.
5. 🗓️ **הצעה לתוכנית היומית.** שוב שני הבודקים בודקים, ושוב עד 3 תיקונים.
6. ✅ **התוכנית מוכנה.** ואם אחרי 3 ניסיונות עדיין אין פתרון: ❓ **עוצרים ושואלים את נועה**, עם 2 חלופות מלאות.

**כששני הבודקים אומרים "לא" ביחד** (למשל, התקציב: "תיקחו את המלון הזול", והאילוצים: "במלון הזול יש 24 מדרגות, ודנה לא יכולה"), סוכן הנסיעות מכריע לפי סדר קבוע: **קודם חוקים, אחר כך כסף, ובסוף רצונות.**
