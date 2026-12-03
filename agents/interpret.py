"""Free-text interpretation used by the CRM and OMS skills.
Free text (customer claims, CSR notes, technician notes) cannot be joined in SQL,
which is the one thing the skills cannot do with SQL alone. Default = transparent keyword rules;
with ANTHROPIC_API_KEY an LLM is used instead. Either way every signal must carry a
verbatim quote from the source text (LLM output that quotes text not present is dropped)."""
import json
import os
import re

SIGNALS = {
    "crm": {
        "HOLD_REQUESTED": r"\b(hold|pause|suspend|stop billing|do not bill|don't bill)\b",
        "CLAIMS_DISCONNECT": r"(moved out|cut off|cut my|disconnected|power was (?:cut|off)|\bleft on\b|supply (?:was )?cut)",
        "ESTIMATE_COMPLAINT": r"\bestimat\w+",
        "ESCALATION_RISK": r"\b(regulator|ombudsman|commission|solicitor|legal action)\b",
    },
    "oms": {
        "ACCESS_FAILED": r"(no access|could not access|couldn't access|not present|nobody home)",
        "LOCKOUT_CONFIRMED": r"\b(locked|sealed|seal \d+|removed|tag left|final read)\b",
    },
}
_NEG = re.compile(r"(\bno\b|\bnot\b|n't|\bnever\b)(\s+\w+){0,3}\s*$")
_DATE = re.compile(r"(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?nov(?:ember)?", re.I)


def _rules(text: str, domain: str) -> list[dict]:
    out = []
    for sig, pat in SIGNALS[domain].items():
        m = re.search(pat, text, re.I)
        if not m or _NEG.search(text[max(0, m.start() - 30):m.start()].lower()):
            continue
        item = dict(signal=sig, quote=text[max(0, m.start() - 25):m.end() + 40].strip(), method="rule", confidence=0.75)
        if sig == "CLAIMS_DISCONNECT" and (d := _DATE.search(text)):
            item["claimed_date"] = f"2026-11-{int(d.group(1)):02d}"
        out.append(item)
    return out


def _llm(text: str, domain: str) -> list[dict]:
    from langchain_anthropic import ChatAnthropic
    allowed = list(SIGNALS[domain])
    prompt = (f"Extract signals from this {domain.upper()} text. Allowed signals: {allowed}. "
              "Return ONLY a JSON list of {\"signal\",\"quote\"(verbatim substring),\"claimed_date\"(YYYY-MM-DD, optional, "
              f"only for CLAIMS_DISCONNECT)}}. Text: {text!r}")
    raw = ChatAnthropic(model="claude-sonnet-5-5", max_tokens=400).invoke(prompt).content
    items = json.loads(raw[raw.index("["):raw.rindex("]") + 1])
    return [dict(i, method="llm", confidence=0.85) for i in items
            if i.get("signal") in allowed and i.get("quote") and i["quote"] in text]


def interpret(text: str | None, domain: str) -> list[dict]:
    if not text:
        return []
    if os.environ.get("ANTHROPIC_API_KEY"):
        try:
            return _llm(text, domain)
        except Exception:
            pass
    return _rules(text, domain)
