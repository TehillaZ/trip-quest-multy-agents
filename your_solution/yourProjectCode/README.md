# Trip Quest: Project Code

A team of AI agents that plans a group trip. LLM agents (Gemini or Amazon Bedrock, one setting) propose, and deterministic Python agents check every proposal against the data pack.

## How to run
From this folder (`your_solution/yourProjectCode`), on Windows PowerShell (on macOS/Linux use `python3` and `source .venv/bin/activate`):

```powershell
py -m venv .venv; .venv\Scripts\Activate.ps1; pip install -r requirements.txt
copy .env.example .env      # choose LLM_PROVIDER and fill in its key
python -m pytest -q         # all automated tests (no API key needed)
python -m orchestrator.run s1 s2 s3 s4  # stage 4: the whole team -> ../outputs/ (calls the LLM)
python ../../instructions_and_data/selfValidationTool/validate.py  # the official validator
python -m agent_tests.run constraints   # stage 3: run one agent alone on its fixed test input (or: budget, logistics, itinerary)
python -m single_agent.run s2 s3        # stage 1: the single-agent baseline (calls the LLM)
```

## What is in this folder

| Folder / file | What it is | What it produces |
|---|---|---|
| `agents/` | The agents themselves: `travel_agent.py` (the orchestrator), `constraints_agent.py` (rules, absolute veto), `budget_agent.py` (money, negotiable veto), `logistics_agent.py` and `itinerary_agent.py` (LLM proposers, prompts in `prompts/`), plus helpers `proposer.py` (the shared ask, self-check and retry loop of the two LLM proposers), `constraints_filters.py` (pre-filters for the proposers) and `proposal_format.py` (input shape checks) | Used by everything else |
| `common/` | Shared tools: `data_loader.py` (reads the scenarios and data pack), `wishes.py` (which activities and hotels answer each wish, shared by three agents), `tradeoffs.py` (writes the trade-offs from the final plan), `llm_client.py` (the only place that calls the LLM: Gemini or Bedrock, with retries and robust JSON parsing), `time_utils.py` (dates and times) | Used by everything else |
| `single_agent/` | Stage 1 script: one agent with one prompt (`prompt.md`) gets everything | `../stage1-single-agent/runs/<model>/<time>/trip_plan_<id>.json` |
| `agent_tests/` | Stage 3 script: runs one agent alone on `test_input.json` | `../stage3-agents/<agent>/test_output.json` |
| `orchestrator/` | Stage 4 script: `python -m orchestrator.run s1 s2 s3 s4` runs the Travel Agent (`agents/travel_agent.py`) with the whole team | `../outputs/trip_plan_<id>.json`, `../outputs/trace_<id>.json` |
| `orchestrator/` (demo) | `python -m orchestrator.run --no-self-check` runs the same team with the proposers' self-check off, so the vetoes between agents show | `../stage4-travel-agent/demo_no_self_check/` |
| `orchestrator/stability.py` | `python -m orchestrator.stability --runs 3` runs each scenario 3 times and checks every run with the official validator | `../stage4-travel-agent/stability/` |
| `tests/` | Automated pytest tests, including a cross-check against the official self-validator | Pass / fail in the terminal |
| `.env.example` | The environment variables needed, without values | Copy to `.env` (never committed) |
| `requirements.txt` | Python packages | |

## Environment variables
| Name | Meaning |
|---|---|
| `LLM_PROVIDER` | `gemini` (default) or `bedrock`. The agents don't change, only the client |
| `GEMINI_API_KEY` | Your Gemini API key (when `LLM_PROVIDER=gemini`) |
| `GEMINI_MODEL` | Gemini model (default `gemini-2.5-flash`) |
| `AWS_BEARER_TOKEN_BEDROCK` | Optional Bedrock API key, read from your operating-system environment. Without it, your AWS profile is used (for example after `aws login`) |
| `BEDROCK_MODEL` | Bedrock model or inference profile (default `us.anthropic.claude-sonnet-4-6`) |
| `BEDROCK_REGION` | Bedrock Runtime region (default `us-east-1`) |

---

# קוד הפרויקט (עברית)

צוות של סוכני AI שמתכנן טיול קבוצתי. סוכני ה-LLM ‏(Gemini או Amazon Bedrock, לפי הגדרה אחת) מציעים, וסוכנים דטרמיניסטיים ב-Python בודקים כל הצעה מול חבילת הנתונים.

## איך מריצים
מתוך התיקייה הזאת (`your_solution/yourProjectCode`), ב-PowerShell:
1. **התקנה:** `py -m venv .venv`, אחר כך `.venv\Scripts\Activate.ps1`, ואז `pip install -r requirements.txt`.
2. **הגדרות:** מעתיקים את `.env.example` ל-`.env`, ובוחרים ספק ב-`LLM_PROVIDER`: ‏`gemini` (ברירת המחדל, צריך `GEMINI_API_KEY`) או `bedrock` (מפתח `AWS_BEARER_TOKEN_BEDROCK` ממשתני הסביבה, או פרופיל AWS אחרי `aws login`).
3. **טסטים:** `python -m pytest -q`. לא צריך בשבילם מפתח.
4. **שלב 3, בדיקה בודדת:** `python -m agent_tests.run constraints`, או `budget` / `logistics` / `itinerary` במקום `constraints`. ‏`logistics` ו-`itinerary` קוראים למודל.
5. **שלב 1, הסוכן היחיד:** `python -m single_agent.run s2 s3`. הפקודה הזו קוראת למודל.
6. **שלב 4, כל הצוות:** `python -m orchestrator.run s1 s2 s3 s4` (קורא למודל), ואחריו הבודק הרשמי: `python ../../instructions_and_data/selfValidationTool/validate.py`.

## מה יש בתיקייה
- **`agents/`**: הסוכנים עצמם. סוכן הנסיעות (המנהל), סוכן האילוצים (חוקים, וטו מוחלט), סוכן התקציב (כסף, וטו גמיש), סוכן הלוגיסטיקה וסוכן המסלול (מציעים, LLM, הפרומפטים ב-`prompts/`), וקבצי עזר: `proposer.py` (לולאת השאלה, הבדיקה העצמית והניסיון החוזר של שני המציעים), סינון מראש למציעים ובדיקת מבנה של הצעה.
- **`common/`**: כלים משותפים. טעינת נתונים, חיבור למודל, Gemini או Bedrock (המקום היחיד שקורא למודל), תאריכים, והגדרת הרצונות (`wishes.py`: איזו פעילות ואיזה מלון עונים על כל רצון, משותף לשלושה סוכנים), והפשרות (`tradeoffs.py`: נכתבות מתוך התוכנית הסופית).
- **`single_agent/`**: הסקריפט של שלב 1. הוא כותב את התשובות של הסוכן היחיד ל-`stage1-single-agent/runs/`.
- **`agent_tests/`**: הסקריפט של שלב 3. הוא מריץ סוכן אחד לבד וכותב את `test_output.json` לתיקייה של הסוכן ב-`stage3-agents/`.
- **`orchestrator/`**: הסקריפט של שלב 4. `python -m orchestrator.run s1 s2 s3 s4` מריץ את סוכן הנסיעות (`agents/travel_agent.py`) עם כל הצוות, וכותב את `trip_plan_<id>.json` ואת `trace_<id>.json` לתיקייה `outputs/`.
  - `--no-self-check`: הדגמה. אותו צוות, בלי הבדיקה העצמית של המציעים, כדי שרואים את הפסילות בין הסוכנים. הפלט נכתב ל-`stage4-travel-agent/demo_no_self_check/`.
  - `python -m orchestrator.stability --runs 3`: מריץ כל תרחיש 3 פעמים ובודק כל ריצה בבודק הרשמי. הפלט נכתב ל-`stage4-travel-agent/stability/`.
- **`tests/`**: טסטים אוטומטיים, כולל השוואה לבודק העצמי הרשמי.
- **`.env.example`**: שמות משתני הסביבה בלי ערכים. הקובץ `.env` האמיתי לא עולה לגיט.
