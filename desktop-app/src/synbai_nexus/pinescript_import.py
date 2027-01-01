"""Bounded static review for user-supplied TradingView Pine Script source."""

from __future__ import annotations

import re
from pathlib import PurePath


MAX_SOURCE_BYTES = 256 * 1024


def _mask_comments_and_strings(source: str) -> str:
    """Blank comments and string contents while retaining positions and newlines."""
    out = list(source)
    i = 0
    state = "code"
    while i < len(source):
        ch = source[i]
        nxt = source[i + 1] if i + 1 < len(source) else ""
        if state == "code":
            if ch == "/" and nxt == "/":
                out[i] = out[i + 1] = " "
                i += 2
                state = "line"
                continue
            if ch == "/" and nxt == "*":
                out[i] = out[i + 1] = " "
                i += 2
                state = "block"
                continue
            if ch == '"':
                out[i] = " "
                state = "string"
        elif state == "line":
            if ch == "\n":
                state = "code"
            else:
                out[i] = " "
        elif state == "block":
            if ch == "*" and nxt == "/":
                out[i] = out[i + 1] = " "
                i += 2
                state = "code"
                continue
            if ch != "\n":
                out[i] = " "
        elif state == "string":
            if ch == "\\":
                out[i] = " "
                if i + 1 < len(source):
                    if source[i + 1] != "\n":
                        out[i + 1] = " "
                    i += 2
                    continue
            elif ch == '"':
                out[i] = " "
                state = "code"
            elif ch != "\n":
                out[i] = " "
        i += 1
    return "".join(out)


def analyze_pinescript_source(filename: str, source: str) -> dict:
    """Inspect Pine source without compiling, importing, or executing it."""
    if not isinstance(source, str) or not source.strip():
        raise ValueError("The Pine Script source file is empty.")
    if "\x00" in source:
        raise ValueError("The file is not plain-text Pine Script source.")
    size = len(source.encode("utf-8"))
    if size > MAX_SOURCE_BYTES:
        raise ValueError("The Pine Script source exceeds the 256 KB import limit.")

    clean = _mask_comments_and_strings(source)
    errors: list[str] = []
    warnings: list[str] = []
    pairs = {"}": "{", ")": "(", "]": "["}
    stack: list[str] = []
    for char in clean:
        if char in "{([":
            stack.append(char)
        elif char in pairs:
            if not stack or stack.pop() != pairs[char]:
                errors.append("Mismatched or unexpected delimiter in source.")
                break
    if stack and not errors:
        errors.append("Unclosed delimiter in source.")

    version_match = re.search(r"^\s*//@version\s*=\s*(\d+)\s*$", source, re.M)
    version = int(version_match.group(1)) if version_match else None
    if version is None:
        errors.append("Pine version annotation (for example, //@version=6) was not found.")
    elif version not in (4, 5, 6):
        warnings.append(f"Pine version {version} is not one of the currently supported versions 4–6.")

    declarations = sorted(set(re.findall(r"\b(indicator|study|strategy|library)\s*\(", clean)))
    if not declarations:
        errors.append("No indicator(), strategy(), or library() declaration was found.")
    calls = sorted({name for name in ("strategy.entry", "strategy.order", "strategy.exit", "strategy.close",
                                      "strategy.close_all", "request.security", "alert", "alertcondition")
                    if re.search(rf"\b{re.escape(name)}\s*\(", clean)})
    security_lookahead = bool(re.search(r"lookahead\s*=\s*barmerge\.lookahead_on", clean))
    repaint_risks = []
    if security_lookahead:
        repaint_risks.append("request.security uses barmerge.lookahead_on; this can expose future data in historical bars.")
    if re.search(r"\brequest\.(?:security|security_lower_tf)\s*\(", clean):
        warnings.append("Higher/lower-timeframe request behavior depends on chart settings and requires manual repaint review.")
    if re.search(r"\b(?:strategy|indicator)\s*\([^\n]*(?:calc_on_every_tick\s*=\s*true|process_orders_on_close\s*=\s*true)", clean):
        warnings.append("Intrabar or same-bar order settings can make results differ from SYNBAI's next-open research model.")
    if re.search(r"\b(?:import|export)\s+[A-Za-z_]", clean):
        warnings.append("Pine libraries or imported dependencies may be unavailable in the recipient's TradingView account.")
    if re.search(r"\bstrategy\s*\(", clean) and not any(name.startswith("strategy.") for name in calls):
        warnings.append("A strategy declaration was found but no common strategy order call was detected.")
    if not any(name.startswith("plot") for name in re.findall(r"\bplot\w*\s*\(", clean)) and "strategy" not in declarations:
        warnings.append("No common plot call was detected; verify the script produces a visible output.")
    warnings.append("Static review only. TradingView compilation, chart behavior, repainting, strategy results, and live trading were not validated.")

    return {
        "source_name": PurePath(filename).name[:180],
        "source_bytes": size,
        "pine_version": version,
        "script_types": declarations,
        "review_status": "needs_tradingview_compile" if not errors else "source_review_failed",
        "validation_scope": "static_source_review_only",
        "errors": errors,
        "warnings": warnings,
        "calls_detected": calls,
        "repaint_risks": repaint_risks,
        "compiled": False,
        "executed": False,
        "live_validated": False,
    }
