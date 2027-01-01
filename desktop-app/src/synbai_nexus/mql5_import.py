"""Bounded static review for user-supplied MQL5 expert-advisor source."""

from __future__ import annotations

import re
from pathlib import PurePath


MAX_SOURCE_BYTES = 48 * 1024

_INDICATORS = (
    "iMA", "iRSI", "iATR", "iADX", "iBands", "iMACD", "iStochastic",
    "iCCI", "iMomentum", "iIchimoku", "iSAR", "iWPR", "iCustom",
)
_SENSITIVE = {
    "dll_import": re.compile(r"\b#import\s+\".*?\.dll\"", re.I),
    "web_request": re.compile(r"\bWebRequest\s*\(", re.I),
    "file_access": re.compile(r"\bFile(Open|Write|Read|Delete|Move|Copy)\w*\s*\(", re.I),
    "shell_execution": re.compile(r"\bShellExecute\s*\(", re.I),
}


def _mask_comments_and_strings(source: str) -> str:
    """Replace comments and string contents while preserving delimiters/newlines."""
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


def analyze_mql5_source(filename: str, source: str) -> dict:
    """Inspect source without compiling, loading, or executing it."""
    if not isinstance(source, str) or not source.strip():
        raise ValueError("The MQL5 source file is empty.")
    if "\x00" in source:
        raise ValueError("The file is not plain-text MQL5 source.")
    if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise ValueError("The MQL5 source exceeds the 48 KB import limit.")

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

    handlers = sorted(set(re.findall(r"\b(OnInit|OnDeinit|OnTick|OnTimer|OnTrade|OnTradeTransaction|OnChartEvent|OnTester)\s*\(", clean)))
    is_expert = bool(re.search(r"\b(OnTick|OnTimer|OnTrade|OnTradeTransaction)\s*\(", clean))
    if not is_expert:
        errors.append("No Expert Advisor event handler (such as OnTick) was found; this may be an indicator or include file.")
    if not re.search(r"\b(?:void|int|bool)\s+(?:OnInit|OnTick|OnTimer|OnTrade|OnTradeTransaction)\s*\(", clean):
        warnings.append("Event-handler declaration could not be confirmed; MetaEditor compilation is required.")

    includes = sorted(set(re.findall(r"^\s*#include\s*[<\"]([^>\"]+)[>\"]", source, re.M)))
    inputs = []
    for match in re.finditer(r"^\s*(?:input|sinput)\s+([A-Za-z_][\w<>]*)\s+([A-Za-z_]\w*)\s*(?:=\s*([^;]+))?\s*;", source, re.M):
        inputs.append({"type": match.group(1), "name": match.group(2), "default": (match.group(3) or "").strip()[:120]})
    indicators = sorted({name for name in _INDICATORS if re.search(rf"\b{re.escape(name)}\s*\(", clean)})
    trade_calls = sorted({name for name in ("OrderSend", "OrderSendAsync", "PositionOpen", "Buy", "Sell", "BuyLimit", "SellLimit", "BuyStop", "SellStop") if re.search(rf"\b{re.escape(name)}\s*\(", clean)})
    sensitive = [name for name, pattern in _SENSITIVE.items() if pattern.search(clean)]

    if includes:
        warnings.append("External include dependencies were referenced and are not bundled for review: " + ", ".join(includes[:12]))
    if not indicators:
        warnings.append("No common built-in indicator calls were detected; logic may use custom indicators, price action, or helper functions.")
    if sensitive:
        warnings.append("Review these capabilities before compilation/execution: " + ", ".join(sensitive))
    if re.search(r"\bOnTradeTransaction\s*\(", clean):
        warnings.append("The strategy reacts to trade/account events; static review does not establish behavior or risk controls.")

    return {
        "source_name": PurePath(filename).name[:180],
        "source_bytes": len(source.encode("utf-8")),
        "review_status": "needs_metaeditor_compile" if not errors else "source_review_failed",
        "validation_scope": "static_source_review_only",
        "errors": errors,
        "warnings": warnings,
        "event_handlers": handlers,
        "indicators_detected": indicators,
        "trade_calls_detected": trade_calls,
        "inputs_detected": inputs[:100],
        "external_includes": includes[:30],
        "sensitive_capabilities": sensitive,
        "compiled": False,
        "executed": False,
        "live_validated": False,
    }
