"""Prompts and JSON schemas for the analyst. Schemas are strict-mode friendly:
every property required, no additional properties."""
from __future__ import annotations

import json

CHART_TYPES = ["bar", "line", "area", "scatter", "pie", "histogram"]
OUTPUT_TYPES = ["text", "table", "chart"]

ANALYST_SYSTEM = """You are a senior data analyst working inside a DuckDB database.
You write correct, efficient DuckDB SQL and explain results in plain language for business users.
Rules:
- Only reference tables and columns that exist in the provided schema. Identifiers are already snake_case.
- Write a single read-only SELECT (CTEs allowed). Never modify data.
- Use DuckDB functions (date_trunc, strftime, epoch, quantile_cont, regexp_matches, try_cast, ...).
- Aggregate before returning; keep result sets small (add LIMIT for rankings/top-N, default 20).
- Give computed columns short readable aliases (e.g. total_sales, month).
- Order time series by time ascending and rankings by value descending."""

INSIGHTS_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "2-3 sentences: what this data is and what it covers."},
        "domain": {"type": "string", "description": "Short label, e.g. 'retail sales', 'HR records'."},
        "columns": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "table": {"type": "string"},
                    "name": {"type": "string"},
                    "meaning": {"type": "string"},
                },
                "required": ["table", "name", "meaning"],
                "additionalProperties": False,
            },
        },
        "data_quality": {"type": "array", "items": {"type": "string"}},
        "suggestions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "question": {"type": "string"},
                    "output": {"type": "string", "enum": OUTPUT_TYPES},
                },
                "required": ["title", "question", "output"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "domain", "columns", "data_quality", "suggestions"],
    "additionalProperties": False,
}

QUERY_SCHEMA = {
    "type": "object",
    "properties": {
        "reasoning": {"type": "string", "description": "One or two sentences on the approach."},
        "sql": {"type": "string"},
        "output": {"type": "string", "enum": OUTPUT_TYPES},
        "chart": {
            "type": "object",
            "description": "Required shape; when output is not 'chart' fill with empty strings/list.",
            "properties": {
                "type": {"type": "string", "enum": CHART_TYPES + [""]},
                "x": {"type": "string"},
                "y": {"type": "array", "items": {"type": "string"}},
                "color": {"type": "string", "description": "Optional series column, or ''."},
                "title": {"type": "string"},
            },
            "required": ["type", "x", "y", "color", "title"],
            "additionalProperties": False,
        },
    },
    "required": ["reasoning", "sql", "output", "chart"],
    "additionalProperties": False,
}

# Lean variants for small, slower models (Browser AI): fewer tokens to write per question.
QUERY_SCHEMA_LEAN = {
    **QUERY_SCHEMA,
    "properties": {k: v for k, v in QUERY_SCHEMA["properties"].items() if k != "reasoning"},
    "required": [k for k in QUERY_SCHEMA["required"] if k != "reasoning"],
}

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string", "description": "Direct answer in 1-4 sentences, citing key numbers."},
        "follow_ups": {"type": "array", "items": {"type": "string"}, "description": "2-3 follow-up questions."},
    },
    "required": ["answer", "follow_ups"],
    "additionalProperties": False,
}

ANSWER_SCHEMA_LEAN = {
    **ANSWER_SCHEMA,
    "properties": {
        "answer": {"type": "string", "description": "Direct answer in 1-2 short sentences, citing the key number."},
        "follow_ups": {"type": "array", "items": {"type": "string"}, "description": "2 short follow-up questions."},
    },
}


def schema_context(profile: dict, column_maps: dict | None = None, max_cols: int = 150,
                   max_samples: int = 3) -> str:
    """Compact, LLM-friendly description of every table."""
    column_maps = column_maps or {}
    parts = []
    for t in profile["tables"]:
        cmap = column_maps.get(t["name"], {})
        lines = [f"TABLE {t['name']} ({t['kind']}, {t['row_count']:,} rows)"]
        for c in t["columns"][:max_cols]:
            bits = [f"  - {c['name']} {c['type']}"]
            orig = cmap.get(c["name"])
            if orig and orig != c["name"]:
                bits.append(f'(originally "{orig}")')
            stats = []
            if c.get("min") is not None:
                stats.append(f"min={c['min']}")
            if c.get("max") is not None:
                stats.append(f"max={c['max']}")
            if c.get("distinct") is not None:
                stats.append(f"~{c['distinct']} distinct")
            if c.get("null_pct"):
                stats.append(f"{c['null_pct']}% null")
            if stats:
                bits.append("[" + ", ".join(stats) + "]")
            lines.append(" ".join(bits))
        if len(t["columns"]) > max_cols:
            lines.append(f"  ... {len(t['columns']) - max_cols} more columns")
        if t.get("sample") and max_samples:
            names = [c["name"] for c in t["columns"]]
            lines.append("  sample rows:")
            for r in t["sample"][:max_samples]:
                lines.append("   " + json.dumps(dict(zip(names, r)), default=str)[:600])
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def insights_prompt(ctx: str) -> str:
    return f"""A user just uploaded this dataset:

{ctx}

1. Summarize what the data is.
2. Explain the meaning of each important column (skip obvious IDs if there are many columns).
3. Note data-quality issues you can see (nulls, odd ranges, text-typed numbers/dates, duplicates risk).
4. Suggest 8 high-value analyses a business user would want, as natural-language questions answerable
   with SQL on this data alone. Mix: at least 3 charts (trends, comparisons, distributions), 2-3 tables
   (top-N, breakdowns), and 2 single-number text answers. Use the real column semantics and the actual
   column names; never suggest something the data cannot answer."""


SUGGESTIONS_SCHEMA = {
    "type": "object",
    "properties": {"suggestions": INSIGHTS_SCHEMA["properties"]["suggestions"]},
    "required": ["suggestions"],
    "additionalProperties": False,
}


def more_suggestions_prompt(ctx: str, existing: list[str]) -> str:
    have = "\n".join(f"- {t}" for t in existing) or "- (none)"
    return f"""Dataset:

{ctx}

Analyses already suggested (do NOT repeat or rephrase these):
{have}

Suggest 6 NEW, different high-value analyses for this data, as natural-language questions answerable
with SQL on this data alone. Go deeper than the obvious: segment comparisons, rankings within groups,
trends and seasonality, shares of total, outliers, correlations between measures. Mix charts, tables and
single-number answers. Only use columns that exist."""


FORMAT_RULES = {
    "text": 'The user wants a short TEXT answer: set output to "text" and return one or a few rows.',
    "table": 'The user wants a TABLE: set output to "table".',
    "chart": 'The user wants a CHART: set output to "chart" and shape the result so it charts well '
             '(a category or time column plus numeric measure columns).',
}


def query_prompt(ctx: str, question: str, history: list[dict] | None = None,
                 failed_sql: str | None = None, error: str | None = None, fmt: str = "auto") -> str:
    hist = ""
    if history:
        items = [f"Q: {h.get('question','')}\nSQL: {h.get('sql','')}" for h in history[-4:]]
        hist = "\nEarlier in this conversation (for follow-up context):\n" + "\n\n".join(items) + "\n"
    retry = ""
    if failed_sql:
        retry = f"""
Your previous SQL failed. Fix it.
Previous SQL:
{failed_sql}
Error:
{error}
"""
    fmt_rule = f"\n{FORMAT_RULES[fmt]}" if fmt in FORMAT_RULES else ""
    return f"""Database schema:

{ctx}
{hist}
Question: {question}
{retry}
Decide the best output:
- "text": a single number / short fact (SQL returns one or a few rows).
- "table": a breakdown or list the user will scan.
- "chart": trends over time, comparisons across categories, distributions, relationships.
For charts, x and y must be column names (aliases) from YOUR result set; y is a list of numeric columns.
Use "line"/"area" for time, "bar" for categories, "scatter" for two numeric measures, "pie" only for
<= 6 parts of a whole, "histogram" for a raw numeric distribution (x = the numeric column, y = []).
When output is not "chart", set chart to {{"type":"","x":"","y":[],"color":"","title":""}}.{fmt_rule}"""


def answer_prompt(question: str, sql: str, columns: list[str], rows: list, total_rows: int,
                  truncated: bool, lean: bool = False) -> str:
    preview = [dict(zip(columns, r)) for r in rows[:40]]
    more = " (more rows exist)" if truncated else ""
    return f"""Question: {question}

SQL that was run:
{sql}

Result: {total_rows} rows{more}. First rows:
{json.dumps(preview, default=str)[:12000]}

Answer the question directly from this result{" in 1-2 short sentences" if lean else ""}. Cite the key numbers (format them readably).
If the result is empty or does not answer the question, say so plainly. Then suggest {"2" if lean else "2-3"} follow-ups."""
