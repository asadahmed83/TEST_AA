"""AI-assisted analysis: understand a dataset, suggest analyses, answer questions."""
from __future__ import annotations

from . import engine
from .brain import BrainError, get_brain
from .brain.prompts import (
    ANALYST_SYSTEM,
    ANSWER_SCHEMA,
    CHART_TYPES,
    INSIGHTS_SCHEMA,
    QUERY_SCHEMA,
    answer_prompt,
    insights_prompt,
    query_prompt,
    schema_context,
)
from .config import get_settings


def _ctx(meta: dict) -> str:
    return schema_context(meta["profile"], meta.get("column_maps"))


def get_insights(ds_id: str, refresh: bool = False) -> dict:
    meta = engine.load_meta(ds_id)
    if meta.get("insights") and not refresh:
        return meta["insights"]
    brain = get_brain()
    out = brain.complete_json(ANALYST_SYSTEM, insights_prompt(_ctx(meta)), INSIGHTS_SCHEMA)
    out["suggestions"] = [s for s in out.get("suggestions", []) if s.get("question")][:8]
    out["generated_by"] = f"{brain.provider}:{brain.model}"
    meta["insights"] = out
    engine.save_meta(ds_id, meta)
    return out


def ask(ds_id: str, question: str, history: list[dict] | None = None) -> dict:
    question = (question or "").strip()
    if not question:
        raise BrainError("Please type a question.")
    meta = engine.load_meta(ds_id)
    ctx = _ctx(meta)
    brain = get_brain()
    retries = max(0, get_settings().sql_retry_attempts)

    plan = brain.complete_json(ANALYST_SYSTEM, query_prompt(ctx, question, history), QUERY_SCHEMA)
    attempts = []
    result = None
    for attempt in range(retries + 1):
        sql = (plan.get("sql") or "").strip()
        try:
            result = engine.run_query(ds_id, sql, mode="ai")
            attempts.append({"sql": sql, "error": None})
            break
        except engine.QueryError as e:
            attempts.append({"sql": sql, "error": str(e)})
            if attempt == retries:
                return {
                    "ok": False,
                    "question": question,
                    "sql": sql,
                    "error": f"I couldn't write working SQL for that. Last error: {e}",
                    "attempts": attempts,
                }
            plan = brain.complete_json(
                ANALYST_SYSTEM,
                query_prompt(ctx, question, history, failed_sql=sql, error=str(e)),
                QUERY_SCHEMA,
            )

    col_names = [c["name"] for c in result["columns"]]
    output, chart = _validate_output(plan, col_names, result)

    try:
        ans = brain.complete_json(
            ANALYST_SYSTEM,
            answer_prompt(question, sql, col_names, result["rows"], result["row_count"], result["truncated"]),
            ANSWER_SCHEMA,
        )
    except BrainError as e:
        ans = {"answer": f"(Query ran, but the summary failed: {e})", "follow_ups": []}

    return {
        "ok": True,
        "question": question,
        "reasoning": plan.get("reasoning", ""),
        "sql": sql,
        "output": output,
        "chart": chart,
        "answer": ans.get("answer", ""),
        "follow_ups": ans.get("follow_ups", [])[:3],
        "result": result,
        "attempts": attempts,
        "brain": f"{brain.provider}:{brain.model}",
    }


def _validate_output(plan: dict, cols: list[str], result: dict) -> tuple[str, dict | None]:
    """Trust but verify the model's chart spec against the real result columns."""
    output = plan.get("output") if plan.get("output") in ("text", "table", "chart") else "table"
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
