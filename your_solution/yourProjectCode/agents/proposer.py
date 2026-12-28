"""The shared ask-check-retry loop of the two LLM proposers (Logistics and Itinerary).

Each proposer gives a `check_answer(answer)` function that turns one model answer into an attempt:
  {"_problems": [...], "_score": (...), "_last": {...}, ...whatever the proposer returns...}
- `_problems`: everything the self-check found, in words the model can act on (empty = done),
- `_score`:    a tuple used to rank attempts, lower is better (the proposer puts the team's
               priority order in it: constraints > budget > wishes),
- `_last`:     a feedback item with the model's own last answer, so the next try edits it.
The loop asks, checks, sends the problems back (up to MAX_RETRIES extra calls), and returns the
BEST attempt, not the last one. The self-check is not a veto: the checkers still decide.
"""

import json
import logging

MAX_RETRIES = 2  # extra calls after the first answer
INTERNAL_KEYS = ("_problems", "_score", "_last")

logger = logging.getLogger(__name__)


def broken_json_answer(error: json.JSONDecodeError) -> dict:
    """A broken JSON answer is a shape problem worth another try, not a crash."""
    return {"_broken_json": str(error)}


def broken_json_problems(answer: dict) -> list[str]:
    return [f"Your answer was not valid JSON ({answer['_broken_json']})"] if "_broken_json" in answer else []


def explained_travelers(tradeoffs) -> set[str]:
    """Travelers the model wrote a trade-off for (so a missed wish is at least explained)."""
    if not isinstance(tradeoffs, list):
        return set()
    return {t.get("traveler_id") for t in tradeoffs if isinstance(t, dict)}


def self_check_feedback(agent_name: str, problems: list[str], last: dict | None) -> list[dict]:
    """What goes back to the model: each problem, plus its own last answer so it can edit it."""
    feedback = [{"agent": agent_name, "type": "self_check", "detail": p} for p in problems]
    if last:
        feedback.append({"agent": agent_name, **last})
    return feedback


def short_error(error: Exception) -> str:
    """'429 RESOURCE_EXHAUSTED' for the trace; the full provider answer (a page of JSON) stays in the log."""
    return str(error).split(". {", 1)[0]


def ask_with_self_check(agent_name: str, ask, system_prompt: str, task: dict,
                        feedback: list[dict] | None, check_answer) -> dict:
    """Ask the model, self-check each answer, retry with the problems, return the best attempt.
    Returns {agent, ...best attempt..., attempts, chosen_attempt, self_check} or {agent, error, attempts}.
    `self_check` lists every attempt's problems, so the Travel Agent can show them in the trace."""
    tried = []
    while True:
        try:
            answer = ask(system_prompt, json.dumps(task, ensure_ascii=False))
        except json.JSONDecodeError as error:
            answer = broken_json_answer(error)
        except Exception as error:  # network, quota
            logger.exception("%s Agent: the LLM call failed", agent_name.capitalize())
            if tried:  # keep what we already have rather than lose it
                break
            return {"agent": agent_name, "error": f"LLM call failed: {short_error(error)}", "attempts": 1}

        attempt = check_answer(answer if isinstance(answer, dict) else {})
        tried.append(attempt)
        if not attempt["_problems"] or len(tried) > MAX_RETRIES:
            break
        logger.info("%s Agent: attempt %d has %d problems, asking again",
                    agent_name.capitalize(), len(tried), len(attempt["_problems"]))
        task = {**task, "feedback_from_checkers":
                (feedback or []) + self_check_feedback(agent_name, attempt["_problems"], attempt["_last"])}

    best_index = min(range(len(tried)), key=lambda i: tried[i]["_score"])
    best = tried[best_index]
    if best["_problems"]:
        logger.warning("%s Agent: %d problems left after %d attempts (returning attempt %d)",
                       agent_name.capitalize(), len(best["_problems"]), len(tried), best_index + 1)
    result = {k: v for k, v in best.items() if k not in INTERNAL_KEYS}
    history = [{"attempt": n, "problems": a["_problems"]} for n, a in enumerate(tried, 1)]
    return {"agent": agent_name, **result, "attempts": len(tried), "chosen_attempt": best_index + 1,
            "self_check": history}
