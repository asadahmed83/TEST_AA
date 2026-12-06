"""AI-assisted analysis: understand a dataset, suggest analyses, answer questions."""
from __future__ import annotations

import time

from . import engine
from .answer_check import check_answer, plain_summary
from .brain import Brain, BrainError
from .brain.prompts import (
    ANALYST_SYSTEM,
    ANSWER_SCHEMA,
    CHART_TYPES,
    INSIGHTS_SCHEMA,
    ANSWER_SCHEMA_LEAN,
    QUERY_SCHEMA,
    QUERY_SCHEMA_LEAN,
    SUGGESTIONS_SCHEMA,
    answer_prompt,
    more_suggestions_prompt,
    insights_prompt,
    query_prompt,
    schema_context,
)
from .config import get_settings


FORMATS = ("auto", "text", "table", "chart")
MAX_SUGGESTIONS = 30


def _ctx(meta: dict, brain: Brain | None = None) -> str:
    """Schema description; trimmed for brains with a small context window."""
    limit = getattr(brain, "max_context_chars", None)
    tries = [(150, 3)] if not limit else [(150, 3), (80, 2), (50, 1), (30, 0), (15, 0)]
    for max_cols, samples in tries:
        ctx = schema_context(meta["profile"], meta.get("column_maps"), max_cols, samples)
        if not limit or len(ctx) <= limit:
            break
    return ctx


def _clean_suggestions(items, seen: set[str] | None = None) -> list[dict]:
    seen = set() if seen is None else seen
    out = []
    for s in items or []:
        q = (s.get("question") or "").strip()
        k = q.lower()
        if q and k not in seen:
            seen.add(k)
            out.append({"title": s.get("title") or q, "question": q,
                        "output": s.get("output") if s.get("output") in ("text", "table", "chart") else "table"})
    return out


def get_insights(ds_id: str, brain: Brain, refresh: bool = False) -> dict:
    meta = engine.load_meta(ds_id)
    if meta.get("insights") and not refresh:
        return meta["insights"]
    out = brain.complete_json(ANALYST_SYSTEM, insights_prompt(_ctx(meta, brain)), INSIGHTS_SCHEMA)
    out["suggestions"] = _clean_suggestions(out.get("suggestions"))[:10]
    out["generated_by"] = f"{brain.provider}:{brain.model}"
    meta["insights"] = out
    engine.save_meta(ds_id, meta)
    return out


def more_suggestions(ds_id: str, brain: Brain) -> dict:
    """Ask for new analyses that don't repeat the ones already suggested; appends them."""
    meta = engine.load_meta(ds_id)
    ins = meta.get("insights")
    if not ins:
        raise BrainError("Load the dataset's insights first.")
    existing = ins.get("suggestions", [])
    out = brain.complete_json(ANALYST_SYSTEM,
                              more_suggestions_prompt(_ctx(meta, brain), [s["question"] for s in existing]),
                              SUGGESTIONS_SCHEMA)
    seen = {s["question"].strip().lower() for s in existing}
    new = _clean_suggestions(out.get("suggestions"), seen)[: max(0, MAX_SUGGESTIONS - len(existing))]
    ins["suggestions"] = existing + new
    meta["insights"] = ins
    engine.save_meta(ds_id, meta)
    return {"new": new, "suggestions": ins["suggestions"]}


def ask(ds_id: str, question: str, brain: Brain, history: list[dict] | None = None,
        fmt: str = "auto", fast: bool = False) -> dict:
    """Question → SQL (self-correcting) → result → written answer.

    fast=True skips the AI-written answer: the summary comes straight from the data.
    Every step is timed; the timings are returned for the "where did the time go" line.
    """
    question = (question or "").strip()
    if not question:
        raise BrainError("Please type a question.")
    fmt = fmt if fmt in FORMATS else "auto"
    meta = engine.load_meta(ds_id)
    ctx = _ctx(meta, brain)
    retries = max(0, get_settings().sql_retry_attempts) + getattr(brain, "extra_sql_retries", 0)
    lean = getattr(brain, "lean_output", False)
    query_schema = QUERY_SCHEMA_LEAN if lean else QUERY_SCHEMA
    timings: list[dict] = []

    def think(step: str, prompt: str, schema: dict) -> dict:
        t0 = time.perf_counter()
        brain.last_ms = None
        out = brain.complete_json(ANALYST_SYSTEM, prompt, schema)
        # Browser AI reports how long the model took on the device; others are timed here.
        ms = getattr(brain, "last_ms", None)
        timings.append({"step": step, "ms": round(ms if ms is not None else (time.perf_counter() - t0) * 1000)})
        return out

    plan = think("Write SQL", query_prompt(ctx, question, history, fmt=fmt), query_schema)
    attempts = []
    result = None
    for attempt in range(retries + 1):
        sql = (plan.get("sql") or "").strip()
        t0 = time.perf_counter()
        try:
            result = engine.run_query(ds_id, sql, mode="ai")
            timings.append({"step": "Run query", "ms": round((time.perf_counter() - t0) * 1000)})
            attempts.append({"sql": sql, "error": None})
            break
        except engine.QueryError as e:
            timings.append({"step": "Run query (failed)", "ms": round((time.perf_counter() - t0) * 1000)})
            attempts.append({"sql": sql, "error": str(e)})
            if attempt == retries:
                return {
                    "ok": False,
                    "question": question,
                    "sql": sql,
                    "error": f"I couldn't write working SQL for that. Last error: {e}",
                    "attempts": attempts,
                    "timings": timings,
                }
            plan = think("Fix SQL", query_prompt(ctx, question, history, failed_sql=sql, error=str(e), fmt=fmt),
                         query_schema)

    col_names = [c["name"] for c in result["columns"]]
    output, chart = _validate_output(plan, col_names, result, fmt)

    answer_check = None
    if fast:
        ans = {"answer": plain_summary(col_names, result), "follow_ups": []}
    else:
        try:
            ans = think("Write answer",
                        answer_prompt(question, sql, col_names, result["rows"], result["row_count"],
                                      result["truncated"], lean=lean),
                        ANSWER_SCHEMA_LEAN if lean else ANSWER_SCHEMA)
        except BrainError as e:  # (a browser hand-off, NeedCompletion, is not a BrainError: it passes through)
            ans = {"answer": f"(Query ran, but the summary failed: {e})", "follow_ups": []}
        if getattr(brain, "check_numbers", False):
            bad = check_answer(ans.get("answer", ""), result, question)
            answer_check = {"status": "replaced" if bad else "verified", "unmatched": bad}
            if bad:
                ans["answer"] = plain_summary(col_names, result)

    return {
        "ok": True,
        "question": question,
        "reasoning": plan.get("reasoning", ""),
        "sql": sql,
        "output": output,
        "chart": chart,
        "answer": ans.get("answer", ""),
        "follow_ups": ans.get("follow_ups", [])[: 2 if lean else 3],
        "result": result,
        "attempts": attempts,
        "format": fmt,
        "fast": fast,
        "answer_check": answer_check,
        "timings": timings,
        "brain": f"{brain.provider}:{brain.model}",
    }


def _validate_output(plan: dict, cols: list[str], result: dict, fmt: str = "auto") -> tuple[str, dict | None]:
    """Trust but verify the model's chart spec against the real result columns."""
    output = plan.get("output") if plan.get("output") in ("text", "table", "chart") else "table"
    if fmt in ("text", "table"):
        return fmt, None  # the user asked for this format
    if fmt == "chart":
        output = "chart"
    if output != "chart":
        return output, None
    c = plan.get("chart") or {}
    ctype = c.get("type") if c.get("type") in CHART_TYPES else "bar"
    x = c.get("x") if c.get("x") in cols else (cols[0] if cols else "")
    y = [v for v in (c.get("y") or []) if v in cols and v != x]
    numeric = _numeric_cols(result)
    if not y and ctype != "histogram":
        y = [n for n in numeric if n != x][:1]
    color = c.get("color") if c.get("color") in cols and c.get("color") not in (x, *y) else ""
    if not x or (not y and ctype != "histogram") or result["row_count"] == 0:
        return "table", None
    return "chart", {"type": ctype, "x": x, "y": y, "color": color, "title": c.get("title", "")}


def _numeric_cols(result: dict) -> list[str]:
    num_types = ("INT", "DOUBLE", "FLOAT", "DECIMAL", "REAL", "NUMERIC", "HUGEINT", "BIGINT")
    return [c["name"] for c in result["columns"] if any(t in c["type"].upper() for t in num_types)]
