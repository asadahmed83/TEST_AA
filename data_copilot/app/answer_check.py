"""Check that numbers in an AI-written answer really come from the query result.

Small models sometimes write a confident sentence with a made-up or mangled
number. Every number the answer cites must match a value in the result (allowing
for the rounding it was written with, e.g. "1.2M" for 1,234,567, or "32%" for
0.32). If any doesn't, the caller swaps in `plain_summary`, which is built from
the data alone and so can't be wrong.
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime
from decimal import Decimal

# 1,234.5  12.3%  $4.5M  1.2k  -7  (thousands separators optional)
_NUM = re.compile(
    r"(?<![\w.])(-)?[$€£]?\s?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s?(%|[kKmMbB](?:n|illion)?\b|thousand|million|billion)?"
)
_SUFFIX = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "mn": 1e6,
           "b": 1e9, "bn": 1e9, "billion": 1e9}


def _cited_numbers(text: str) -> list[tuple[float, float, str]]:
    """(value, tolerance, raw) for each number cited in the text."""
    out = []
    for m in _NUM.finditer(text or ""):
        sign, whole, frac, suffix = m.group(1), m.group(2), m.group(3) or "", (m.group(4) or "").lower()
        digits = whole.replace(",", "")
        val = float(digits + frac)
        # Half a unit of the last digit written, so honest rounding passes.
        tol = 0.5 * 10 ** (-(len(frac) - 1)) if frac else 0.5
        if suffix == "%":
            out.append((val * (-1 if sign else 1), tol, m.group(0).strip()))
            continue
        mult = _SUFFIX.get(suffix, _SUFFIX.get(suffix[:1], 1.0)) if suffix else 1.0
        if not frac and not suffix and "," not in whole and len(digits) <= 2:
            continue  # small counts like "top 5", "3 regions": not data claims
        if not suffix and not frac and len(digits) == 4 and 1900 <= val <= 2100:
            continue  # years
        out.append(((-val if sign else val) * mult, tol * mult, m.group(0).strip()))
    return out


def _result_numbers(result: dict) -> list[float]:
    vals: list[float] = [float(result.get("row_count", 0))]
    for row in result.get("rows", []):
        for v in row:
            if isinstance(v, bool) or v is None:
                continue
            if isinstance(v, (int, float, Decimal)):
                f = float(v)
                if math.isfinite(f):
                    vals.append(f)
            elif isinstance(v, (date, datetime)):
                vals.append(float(v.year))
            elif isinstance(v, str):
                for m in re.finditer(r"-?\d+(?:\.\d+)?", v):
                    vals.append(float(m.group(0)))
    return vals


def check_answer(answer: str, result: dict, question: str = "") -> list[str]:
    """Numbers in `answer` that don't match the result. Empty list = all good."""
    have = _result_numbers(result)
    in_question = {raw for _, _, raw in _cited_numbers(question)}
    bad = []
    for val, tol, raw in _cited_numbers(answer):
        if raw in in_question:
            continue
        targets = [val]
        if raw.endswith("%"):
            targets.append(val / 100)  # 32% may be stored as 0.32
        ok = any(abs(t - h) <= max(tol, abs(h) * 1e-9) or abs(t - round(h, 2)) <= tol
                 for t in targets for h in have)
        if not ok:
            bad.append(raw)
    return bad


def _fmt(v) -> str:
    if isinstance(v, bool) or v is None:
        return str(v)
    if isinstance(v, (int,)) or (isinstance(v, float) and v.is_integer() and abs(v) < 1e15):
        return f"{int(v):,}"
    if isinstance(v, (float, Decimal)):
        return f"{float(v):,.2f}"
    return str(v)


def plain_summary(columns: list[str], result: dict) -> str:
    """A short answer built only from the data."""
    rows, n = result.get("rows", []), result.get("row_count", 0)
    if not rows:
        return "The query returned no rows, so there's no answer in the data for that."
    first = ", ".join(f"{c.replace('_', ' ')}: {_fmt(v)}" for c, v in zip(columns, rows[0]))
    if n == 1:
        return f"Result: {first}."
    more = "+" if result.get("truncated") else ""
    return f"The result has {n:,}{more} rows. First row: {first}. See the full result below."
