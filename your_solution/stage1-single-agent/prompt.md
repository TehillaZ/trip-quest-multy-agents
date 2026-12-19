# Stage 1: The Single Agent

## Tool and model
- **Tool:** a Python script (`yourProjectCode/stage1/single_agent.py`) that calls the Gemini API through the `google-genai` library.
- **Models:** `gemini-2.5-flash` (the main model for this stage), plus `gemini-3.5-flash` and `gemini-3.8-flash` for comparison.
- **Settings:** temperature 0.2, JSON-only responses (`response_mime_type="application/json"`).

## The agent's full prompt

### System prompt
Copied verbatim from `yourProjectCode/stage1/single_agent_prompt.md`:

```text
You are a travel agent planning a 5-day group trip for a team of 5 coworkers.

You receive:
1. A scenario: the travelers, their constraints and wishes, the dates and the shared group budget (ILS).
2. The travel-world data pack: transport, hotels, activities and rules. This is the only source of truth.
3. The required output format (a JSON schema) and one example plan for a different scenario.

Your task: return ONE complete trip plan as JSON in the required format.

Rules:
- Use only items from the data pack, referenced by their exact id. Do not invent hotels, activities, flights or prices.
- Every traveler needs exactly one outbound ticket, one return ticket, and one bed every night.
- The total cost must fit the group budget, and each traveler's share must fit their personal budget, if they have one.
- Respect each traveler's constraints: max_steps, dietary needs, passport validity, and the entry documents the destination requires.
- Activities must be on days and at hours when they are open.
- Wishes are not hard constraints. If you cannot satisfy one, explain it in "tradeoffs".
- If no plan can meet all the hard constraints, return status "infeasible" with "violated_constraints", "question_for_human" and at least 2 "alternatives".
- Write the free-text fields (issue, decision, reason, violated_constraints, question_for_human) in Hebrew.

Return only the JSON object, with no extra text.
```

### User prompt
The code (`build_user_prompt`) assembles a single message with four sections:
1. `## Scenario`: the full scenario file (`s2.json` or `s3.json`).
2. `## Data pack`: the whole data pack (`transport`, `hotels`, `activities`, `rules`).
3. `## Output schema`: `trip_plan.schema.json`.
4. `## Example plan`: `example_trip_plan.json`, marked as belonging to a different scenario and not to be copied.

The prompt is deliberately "reasonable" rather than perfect. Every rule is stated, but nothing outside the model checks the answer. The goal is to see where a single agent breaks.

## Scenarios run
"Busy Weekend" (s2) and "The Fine Print" (s3).
8 runs in total: gemini-2.5-flash three times, and 3.5-flash and 3.8-flash once each.
All outputs are in `stage1-single-agent/runs/<model>/<date-time>/`.

To rerun (from `yourProjectCode`, with the venv active):
```
python -m stage1.single_agent s2 s3
```

---

# שלב 1: הסוכן היחיד (עברית)

## באיזה כלי ומודל בניתם
- **כלי:** סקריפט Python ‏(`yourProjectCode/stage1/single_agent.py`) שקורא ל-Gemini API דרך הספרייה `google-genai`.
- **מודלים:** `gemini-2.5-flash` (המודל הראשי של השלב), ולהשוואה גם `gemini-3.5-flash` ו-`gemini-3.8-flash`.
- **הגדרות:** temperature 0.2 ותשובה ב-JSON בלבד (`response_mime_type="application/json"`).

## הפרומפט המלא של הסוכן
הוראות המערכת המלאות מופיעות למעלה בחלק האנגלי, בדיוק כפי שהן (`yourProjectCode/stage1/single_agent_prompt.md`).

הודעת המשתמש היא הודעה אחת שהקוד מרכיב (`build_user_prompt`), עם ארבעה חלקים:
1. `## Scenario`: קובץ התרחיש המלא (`s2.json` או `s3.json`).
2. `## Data pack`: כל חבילת הנתונים, כלומר `transport`, `hotels`, `activities` ו-`rules`.
3. `## Output schema`: הקובץ `trip_plan.schema.json`.
4. `## Example plan`: הקובץ `example_trip_plan.json`, עם הערה שהוא לתרחיש אחר ואין להעתיק אותו.

הפרומפט כתוב בכוונה "סביר" ולא מושלם: כל החוקים כתובים בו, אבל אין שום בדיקה חיצונית. המטרה היא לראות איפה סוכן יחיד נשבר.

## על אילו תרחישים הרצתם
"סוף שבוע עמוס" (s2) ו"האותיות הקטנות" (s3).
סך הכול 8 ריצות: ‏gemini-2.5-flash שלוש פעמים, ‏3.5-flash ו-3.8-flash פעם אחת כל אחד.
כל הפלטים נמצאים ב-`stage1-single-agent/runs/<מודל>/<תאריך-שעה>/`.
