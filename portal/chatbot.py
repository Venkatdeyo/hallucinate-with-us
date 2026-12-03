"""Quick-help chatbot. Deterministic and grounded in the customer's own data; it never decides a
dispute, it only answers, explains what it sees, and raises a ticket on the customer's behalf."""
import re
from datetime import datetime, timezone

import config
import portal_store
from portal import data

CATEGORIES = ["Billed after disconnection", "Bill too high / estimated readings", "Payment or refund", "Something else"]
MAIN = ["View my bill", "Why is it high?", "I was disconnected", "Raise a dispute", "Talk to a person"]


def new_session(): return dict(flow=None, draft={})


def _pct(s): return re.sub(r"\s+", " ", s).strip()


def _now(): return datetime.now(timezone.utc).isoformat(timespec="seconds")


def reply(customer_id, sess, text, on_created=None) -> dict:
    """Logs the conversation (customer + bot turns) so it can be saved with any ticket raised."""
    log = sess.setdefault("log", [])
    if (text or "").strip() and not (text.strip().lower() == "hi" and not log):   # skip the auto-greeting trigger
        log.append(dict(role="customer", text=text.strip(), ts=_now()))
    out = _reply(customer_id, sess, text, on_created)
    sess.setdefault("log", []).extend(dict(role="bot", text=m, ts=_now()) for m in out["messages"])
    return out


def _reply(customer_id, sess, text, on_created=None) -> dict:
    t = (text or "").strip().lower()
    b, cons, sup = data.bill(customer_id), data.consumption(customer_id), data.supply_status(customer_id)

    # ---- guided dispute flow
    if sess["flow"] == "category":
        match = next((c for c in CATEGORIES if t == c.lower()), None) or (CATEGORIES[0] if "disconn" in t else None)
        if t in ("cancel", "no thanks"):
            sess.update(flow=None, draft={}); return dict(messages=["No problem. Anything else?"], chips=MAIN)
        if not match:
            return dict(messages=["Please pick what best describes the problem:"], chips=CATEGORIES + ["Cancel"])
        sess["draft"]["category"] = match; sess["flow"] = "details"
        return dict(messages=["Thanks. In a sentence or two, what happened? Include dates if you can (e.g. when you moved out)."], chips=["Cancel"])
    if sess["flow"] == "details":
        if t == "cancel":
            sess.update(flow=None, draft={}); return dict(messages=["Okay, cancelled."], chips=MAIN)
        sess["draft"]["description"] = text.strip(); sess["flow"] = "confirm"
        d = sess["draft"]
        return dict(messages=[f"Here's what I'll send to our billing team:\n• Topic: {d['category']}\n• Your words: “{d['description']}”\n• Bill: {b['bill_id']}",
                              "Shall I submit it?"], chips=["Submit dispute", "Cancel"])
    if sess["flow"] == "confirm":
        if t.startswith("submit") or t in ("yes", "y"):
            d = portal_store.create_dispute(customer_id, "chatbot", sess["draft"]["category"], sess["draft"]["description"],
                                            transcript=list(sess.get("log", [])))
            sess.update(flow=None, draft={}, log=[])      # next ticket gets its own conversation
            if on_created: on_created(d)
            return dict(messages=[f"✅ Done. Your ticket is **{d['dispute_id']}**. We're checking your billing, meter and field records now, "
                                  "and you can follow progress under *My tickets*.", "Want a call back as well?"],
                        chips=["Talk to a person", "No thanks"], dispute=d)
        sess.update(flow=None, draft={}); return dict(messages=["Okay, I haven't submitted anything."], chips=MAIN)

    # ---- intents
    if re.search(r"\b(hi|hello|hey)\b", t) or not t:
        return dict(messages=[f"Hi {b['name'].split()[0]} 👋 I can explain your bill, check your usage, or raise a dispute. What do you need?"], chips=MAIN)
    if re.search(r"disconnect|moved|cut off|cut my|no power|supply", t):
        if not sup["connected"]:
            return dict(messages=[f"Our records show your supply was **{sup['text'].lower()}**.",
                                  f"Your {b['period_start'][:7]} bill still includes **{cons['estimated_days']} days / {cons['estimated_kwh']:.0f} kWh of estimated usage** after that date "
                                  f"(last actual meter reading: {cons['last_actual_read'] or 'none'}). That's worth checking — I can raise a dispute for you."],
                        chips=["Raise a dispute", "No thanks"])
        return dict(messages=["I can't see a completed disconnection on your account — your supply shows as connected. "
                              "If you believe it was cut off, I can raise a dispute so we can check."], chips=["Raise a dispute", "Talk to a person"])
    if re.search(r"high|usage|consum|why|estimate|kwh", t):
        extra = (f" **{cons['estimated_days']} days** of that are estimated (no actual meter reading), {cons['estimated_kwh']:.0f} kWh." if cons["estimated_days"] else " All of it is from actual meter readings.")
        return dict(messages=[f"You used **{b['kwh']:.0f} kWh** this period, about {cons['avg_per_day']} kWh/day.{extra}"],
                    chips=["I was disconnected", "Raise a dispute", "View my bill"])
    if re.search(r"bill|amount|owe|pay|due", t):
        return dict(messages=[f"Your bill **{b['bill_id']}** is **£{b['amount']:.2f}** for {b['period_start']} → {b['period_end']} ({b['kwh']:.0f} kWh at £{b['rate']}/kWh). "
                              f"Due {b['due']}. Status: {b['status']}."], chips=["Why is it high?", "Raise a dispute"])
    if re.search(r"dispute|complain|wrong|incorrect|raise|ticket|refund|overcharg", t):
        sess["flow"] = "category"
        return dict(messages=["I'm sorry about that — let's get it fixed. What's the problem?"], chips=CATEGORIES + ["Cancel"])
    if re.search(r"person|agent|human|call|phone|speak|talk", t):
        return dict(messages=[f"You can call us on **{config.CARE_PHONE}** (Mon–Fri 8am–8pm), or I can arrange a call back — use *Help → Call customer care*."],
                    chips=["Call back", "Raise a dispute"], action="open_call")
    if re.search(r"status|track|my tickets", t):
        ds = portal_store.disputes(customer_id)
        return dict(messages=[("You have " + ", ".join(f"{d['dispute_id']} ({portal_store.STATUS_LABEL[d['status']]})" for d in ds) + ".") if ds else "You have no tickets yet."], chips=MAIN, action="open_tickets")
    if t in ("no thanks", "no", "cancel"):
        return dict(messages=["Okay. I'm here if you need anything."], chips=MAIN)
    return dict(messages=["I'm not sure I understood. Here's what I can help with:"], chips=MAIN)
