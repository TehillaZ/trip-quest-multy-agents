# Trip Quest: Project Code

A team of AI agents that plans a group trip. LLM agents (Gemini) propose, and deterministic Python agents check every proposal against the data pack.

## How to run
From this folder (`your_solution/yourProjectCode`), on Windows PowerShell (on macOS/Linux use `python3` and `source .venv/bin/activate`):

```powershell
py -m venv .venv; .venv\Scripts\Activate.ps1; pip install -r requirements.txt
copy .env.example .env      # then put your Gemini API key in .env
python -m pytest -q         # all automated tests (no API key needed)
python -m agent_tests.run constraints   # stage 3: run one agent alone on its fixed test input (or: budget)
python -m single_agent.run s2 s3        # stage 1: the single-agent baseline (calls Gemini)
```

## What is in this folder

| Folder / file | What it is | What it produces |
|---|---|---|
| `agents/` | The agents themselves: `constraints_agent.py` (rules, absolute veto), `budget_agent.py` (money, negotiable veto), plus helpers `constraints_filters.py` (pre-filters for the proposers) and `proposal_format.py` (input shape checks) | Used by everything else |
| `common/` | Shared tools: `data_loader.py` (reads the scenarios and data pack), `llm_client.py` (the only place that calls Gemini, with retries), `time_utils.py` (dates and times) | Used by everything else |
| `single_agent/` | Stage 1 script: one agent with one prompt (`prompt.md`) gets everything | `../stage1-single-agent/runs/<model>/<time>/trip_plan_<id>.json` |
| `agent_tests/` | Stage 3 script: runs one agent alone on `test_input.json` | `../stage3-agents/<agent>/test_output.json` |
| `tests/` | Automated pytest tests, including a cross-check against the official self-validator | Pass / fail in the terminal |
| `.env.example` | The environment variables needed, without values | Copy to `.env` (never committed) |
| `requirements.txt` | Python packages | |

## Environment variables
| Name | Meaning |
|---|---|
| `GEMINI_API_KEY` | Your Gemini API key. Needed only for scripts that call the LLM |
| `GEMINI_MODEL` | Which Gemini model to use (default `gemini-2.5-flash`) |

---

# קוד הפרויקט (עברית)

צוות של סוכני AI שמתכנן טיול קבוצתי. סוכני ה-LLM ‏(Gemini) מציעים, וסוכנים דטרמיניסטיים ב-Python בודקים כל הצעה מול חבילת הנתונים.

## איך מריצים
מתוך התיקייה הזאת (`your_solution/yourProjectCode`), ב-PowerShell:
1. **התקנה:** `py -m venv .venv`, אחר כך `.venv\Scripts\Activate.ps1`, ואז `pip install -r requirements.txt`.
2. **מפתח:** מעתיקים את `.env.example` ל-`.env` ושמים בו את מפתח ה-Gemini.
3. **טסטים:** `python -m pytest -q`. לא צריך בשבילם מפתח.
4. **שלב 3, בדיקה בודדת:** `python -m agent_tests.run constraints`, או `budget` במקום `constraints`.
5. **שלב 1, הסוכן היחיד:** `python -m single_agent.run s2 s3`. הפקודה הזו קוראת ל-Gemini.

## מה יש בתיקייה
- **`agents/`**: הסוכנים עצמם. סוכן האילוצים (חוקים, וטו מוחלט), סוכן התקציב (כסף, וטו גמיש), ושני קבצי עזר: סינון מראש למציעים ובדיקת מבנה של הצעה.
- **`common/`**: כלים משותפים. טעינת נתונים, חיבור ל-Gemini (המקום היחיד שקורא למודל) ותאריכים.
- **`single_agent/`**: הסקריפט של שלב 1. הוא כותב את התשובות של הסוכן היחיד ל-`stage1-single-agent/runs/`.
- **`agent_tests/`**: הסקריפט של שלב 3. הוא מריץ סוכן אחד לבד וכותב את `test_output.json` לתיקייה של הסוכן ב-`stage3-agents/`.
- **`tests/`**: טסטים אוטומטיים, כולל השוואה לבודק העצמי הרשמי.
- **`.env.example`**: שמות משתני הסביבה בלי ערכים. הקובץ `.env` האמיתי לא עולה לגיט.
