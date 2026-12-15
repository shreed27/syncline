"""Does a coding agent get it right from the docs, before and after a fix?

For one flag: the AI writes a small task the wrong passage would mislead someone on, then does that task twice, once from
the page as it was and once from the page with the fix. Answers are scored by text, not by the AI: the right names and
values are the ones the fix puts in, the wrong ones those it takes out. The result says whether the docs lead an agent to
what the code does; it doesn't run the agent's code.
"""
import re

from . import ai, facts
from .analyze import trim_page
from .core import now_ms


def _pieces(flag: dict) -> tuple[set[str], set[str]]:
    """(names and values only the old text has, those only the new one has), one word each: an answer rarely repeats a whole call."""
    def words(text: str) -> set[str]:
        return {w.strip(".") for p in facts._parts(text) for w in re.split(r"[^\w./-]+|(?<=[A-Za-z_])\.(?=[A-Za-z_])", p) if re.search(r"\w", w)}
    a, b = words(flag.get("before") or ""), words(flag.get("after") or "")
    return a - b, b - a


def _says(text: str, piece: str) -> bool:
    return bool(re.search(r"(?<![\w-])(?<!\d\.)" + re.escape(piece) + r"(?![\w-]|\.\d)", text))


def testable(flag: dict) -> bool:
    """A fix that swaps names or values can be scored by looking for them. Wording, removals and new sections can't."""
    wrong, right = _pieces(flag)
    return flag.get("kind") != "undocumented" and bool(wrong and right)


def passed(answer: str, flag: dict) -> bool:
    wrong, right = _pieces(flag)
    return all(_says(answer, x) for x in right) and not any(_says(answer, x) for x in wrong)


def pages(text: str, flag: dict) -> tuple[str, str] | None:
    """(page before the fix, page after it), whether or not the fix has landed."""
    b, a = flag.get("before") or "", flag.get("after") or ""
    if b and b in text:
        return text, text.replace(b, a, 1)
    if a and a in text:
        return text.replace(a, b, 1), text
    return None


def run(flag: dict, text: str) -> dict:
    """{task, before: {ok, answer}, after: {ok, answer}, at}, or {skipped: why}."""
    if not testable(flag):
        return {"skipped": "This fix doesn't change a name or value, so there's nothing to score.", "at": now_ms()}
    both = pages(text, flag)
    if not both:
        return {"skipped": "The page has changed since this flag was raised.", "at": now_ms()}
    wrong, right = _pieces(flag)
    for _ in range(2):
        task = ai.agent_task(flag=flag, page_text=both[0])
        if task and not any(_says(task, x) for x in wrong | right):
            break
    else:
        return {"skipped": "Syncline couldn't write a task that doesn't give the answer away.", "at": now_ms()}
    out: dict = {"task": task, "at": now_ms(), "model": ai.model_id().split("|")[-1]}
    for when, page, at in (("before", both[0], flag["before"]), ("after", both[1], flag["after"])):
        answer = ai.agent_answer(task=task, page_text=trim_page(page, wrong | right, int(ai.input_budget() * 0.5), [at]))
        out[when] = {"ok": passed(answer, flag), "answer": answer[:1500]}
    return out
