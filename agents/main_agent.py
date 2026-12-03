"""THE main agent: one LangGraph node that orchestrates the whole analysis.
  1. opens the case and resolves customer -> meter
  2. plans which skills (SQL tools) to call, runs them in parallel, isolates any failure
  3. assembles the evidence store (ids, lineage, master data)
  4. runs the conflict & recommendation analysis
Human gates (CSR validation, CSM approval) and outputs are separate graph steps after it."""
from concurrent.futures import ThreadPoolExecutor

from agents import audit, skills
from agents.conflict_agent import conflict_agent
from agents.orchestrator import evidence_store, orchestrator


def main_agent(state):
    s = {**state, **orchestrator(state)}                       # 1. open case
    plan = list(skills.SKILLS)                                 # 2. plan: all six skills (read-only)
    audit.log(s["case_id"], "main_agent", "plan", dict(skills=plan))
    with ThreadPoolExecutor(max_workers=len(plan)) as ex:      #    run in parallel
        futures = {name: ex.submit(skills.SKILLS[name]["fn"], s) for name in plan}
    raw, reports = [], []
    for name, fut in futures.items():
        try:
            r = fut.result()
            raw += r["raw_evidence"]
            reports += r["agent_reports"]
        except Exception as e:                                 #    a crashing skill must not kill the case
            label = skills.SKILLS[name]["label"]
            reports.append(dict(skill=f"{name}_skill", system=label, status="UNAVAILABLE", steps=[], facts=0,
                                findings=0, gaps=[f"{label} skill crashed: {type(e).__name__}: {e}"]))
            audit.log(s["case_id"], "main_agent", "skill_failed", dict(skill=name, error=str(e)))
    s.update(raw_evidence=raw, agent_reports=reports)
    s.update(evidence_store(s))                                # 3. evidence store
    s.update(conflict_agent(s))                                # 4. conflicts + recommendation
    keys = ("meter_id", "started_at", "raw_evidence", "agent_reports", "facts", "master_refs", "conflicts", "recommendation")
    return {k: s[k] for k in keys}
