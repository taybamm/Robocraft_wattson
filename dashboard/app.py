"""Wattson dashboard (Streamlit): human approvals, day plans, the three-way comparison and the audit log.

    .venv\\Scripts\\python.exe -m streamlit run dashboard/app.py

Everything shown is simulated or recorded: no real computer is monitored or controlled, and no API call is made.
"""
import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

import theme

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from wattson import config                                        # noqa: E402
from wattson.approval_center import DEMO_LAB, ApprovalCenter      # noqa: E402
from wattson.llm_planner import PLAN_CACHE_DIR                    # noqa: E402
import run_agent                                                  # noqa: E402

st.set_page_config(page_title="Wattson", page_icon="⚡", layout="wide")
theme.apply()


@st.cache_resource
def center() -> ApprovalCenter:
    c = ApprovalCenter()
    if not c.pcs():                                   # first start: load the demo scenario
        c.reset_demo()
    return c


c = center()
st.caption("Software-only simulation. Virtual PCs; decisions on this page are made by a person.")

tab_run, tab_appr, tab_plans, tab_rep, tab_cmp, tab_audit = st.tabs(
    ["Run agent", "Approvals", "Day plans (Claude)", "Daily report", "Comparison", "Audit log"])

# ============================================================== run agent ====
with tab_run:
    run_agent.render()

# ============================================================== approvals ====
with tab_appr:
    now = c.now()
    with st.container(border=True, key="card_clock"):
        clock, person = st.columns([3, 2], vertical_alignment="center")
        clock.metric("Demo clock", now.strftime("%a %d %b %Y, %H:%M"))
        who = person.text_input("Decided by", value="Lab technician")
        b1, b2, b3 = st.columns(3)
        if b1.button("+15 min", icon=":material/schedule:", use_container_width=True):
            c.advance(15); st.rerun()
        if b2.button("+60 min", icon=":material/history:", use_container_width=True):
            c.advance(60); st.rerun()
        if b3.button("Reset demo", icon=":material/refresh:", use_container_width=True):
            c.reset_demo(); st.rerun()

    st.caption("Demo scenario: the proposals below are scripted to show one case of each kind; they are not planner output. Claude's real day plans are in the next tab.")
    st.info("Class C actions need a person. A request expires one hour after it is made; rejection or no reply "
            "means no action. An approved action is checked again by the safety policy just before it runs.",
            icon=":material/verified_user:")

    pending = c.requests("pending")
    st.subheader(f"Waiting for a decision ({len(pending)})")
    if not pending:
        st.write("No open requests.")
    for r in pending:
        left = (pd.Timestamp(r["expires_at"]) - pd.Timestamp(now)).total_seconds() / 60
        with st.container(border=True, key="card_" + r["request_id"]):
            a, b = st.columns([1, 1])
            a.markdown(theme.tag(r["action"], "blue") + theme.tag(f"Class {r['safety_class']}", "amber")
                       + theme.tag("Needs a person", "violet"), unsafe_allow_html=True)
            a.markdown(f"**PC {r['pc_id']}** in lab {r['lab_id']}")
            a.write(f"State: {r['pc_state']}")
            a.write(r["schedule_context"])
            a.write(f"Reason: {r['reason']}")
            b.metric("Estimated saving", f"{r['energy_kwh']:.3f} kWh", help="until the next class or 16:00 (estimate)")
            b.write(f"Requested {r['requested_at'][11:]} · expires {r['expires_at'][11:]} "
                    f"({max(0, int(left))} min left)")
            k1, k2, k3 = b.columns([4, 3, 5])
            if k1.button("Approve", key="ok" + r["request_id"], type="primary", icon=":material/check:"):
                st.session_state["last"] = c.decide(r["request_id"], True, who); st.rerun()
            if k2.button("Reject", key="no" + r["request_id"], icon=":material/close:"):
                st.session_state["last"] = c.decide(r["request_id"], False, who); st.rerun()
            if k3.button("Student logs in", key="in" + r["request_id"], icon=":material/person:",
                         help="Demo event: the PC comes into use before the decision"):
                c.student_logs_in(r["pc_id"]); st.rerun()

    if "last" in st.session_state:
        last = st.session_state["last"]
        (st.success if last["executed"] else st.warning)(f"{last['request_id']}: {last['outcome']}")

    decided = [r for r in c.requests() if r["status"] != "pending"]
    st.subheader("Decided")
    if decided:
        rows = pd.DataFrame(decided)[["request_id", "pc_id", "action", "status", "decided_by", "decided_at",
                                      "outcome"]]
        st.dataframe(theme.status_colours(rows), hide_index=True, use_container_width=True)
    else:
        st.write("Nothing decided yet.")

    st.subheader(f"Demo PCs (lab {DEMO_LAB})")
    st.dataframe(pd.DataFrame(c.pcs()), hide_index=True, use_container_width=True)

# ============================================================== day plans ====
with tab_plans:
    files = sorted(PLAN_CACHE_DIR.glob("*.json"))
    if not files:
        st.write("No recorded plans yet (run the planner with --planner llm-live).")
    else:
        recs = [json.loads(f.read_text(encoding="utf-8")) for f in files]
        models = sorted({r.get("model", "?") for r in recs})
        from wattson.llm_planner import DEFAULT_MODEL
        m = st.selectbox("Model", models, index=models.index(DEFAULT_MODEL) if DEFAULT_MODEL in models else 0)
        recs = [r for r in recs if r.get("model") == m]
        dates = sorted({r["date"] for r in recs})
        col1, col2 = st.columns(2)
        day = col1.selectbox("Date", dates)
        labs = sorted({r["lab_id"] for r in recs if r["date"] == day})
        lab = col2.selectbox("Lab", labs)
        rec = next(r for r in recs if r["date"] == day and r["lab_id"] == lab)
        u = rec.get("usage", {})
        st.caption(f"Recorded Claude plan ({rec.get('model')}). Tools used: {', '.join(rec.get('tool_calls', []))}. "
                   f"Tokens: {sum(int(u.get(k, 0)) for k in ('input_tokens', 'output_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')):,}. "
                   "A proposal only: every action is reviewed by the safety policy.")
        st.write(rec["plan"].get("summary", ""))
        st.dataframe(pd.DataFrame(rec["plan"]["pcs"]), hide_index=True, use_container_width=True)

# ============================================================== daily report ====
with tab_rep:
    from wattson.report import REPORT_DIR
    reps = sorted(REPORT_DIR.glob("daily_report_*.md"))
    if not reps:
        st.write("Run `python -m wattson.report --planner llm-replay` first.")
    else:
        pick = st.selectbox("Day", [p.stem.replace("daily_report_", "") for p in reps])
        al = REPORT_DIR / "alerts.csv"
        if al.exists():
            a = pd.read_csv(al)
            a = a[a.date == pick]
            k = st.columns(3)
            k[0].metric("Wake failures (after retries)", int((a.type == "wake_failed").sum()))
            k[1].metric("PCs not ready at class start", int((a.type == "pc_not_ready_at_class_start").sum()))
            k[2].metric("PCs flagged for the morning report", int((a.type == "morning_report_flag").sum()))
        st.markdown((REPORT_DIR / f"daily_report_{pick}.md").read_text(encoding="utf-8"))
    weekly = config.SIM_DATA_DIR / "weekly_results_12weeks.csv"
    if weekly.exists():
        st.subheader("12 weeks (60 working days, rule day plans)")
        w = pd.read_csv(weekly)
        st.bar_chart(w.set_index("week")["net_saving_kwh"])
        st.dataframe(w, hide_index=True, use_container_width=True)

# ============================================================== comparison ====
with tab_cmp:
    path = config.SIM_DATA_DIR / "three_way_comparison.json"
    if not path.exists():
        st.write("Run `python -m wattson.compare` first.")
    else:
        d = json.loads(path.read_text(encoding="utf-8"))
        t = pd.DataFrame(d["table"])
        st.caption(f"Simulated week (seed {d['seed']}, {d['days']} days). Planner: {d['planner']}"
                   f"{' / ' + d['model'] if d.get('model') else ''}. No control uses {d['no_control_kwh']} kWh.")
        st.dataframe(t[["arm", "net_saving_kwh", "net_saving_percent", "safety_violations",
                        "pcs_not_ready_at_class_start", "approval_requests", "own_energy_kwh", "llm_energy_kwh"]],
                     hide_index=True, use_container_width=True)
        c1, c2 = st.columns(2)
        c1.write("Net saving (kWh / week)")
        c1.bar_chart(t.set_index("arm")["net_saving_kwh"], horizontal=True)
        c2.write("Safety violations")
        c2.bar_chart(t.set_index("arm")["safety_violations"], horizontal=True)

# ============================================================== audit ====
with tab_audit:
    st.caption("Every proposal, policy decision, human answer and virtual action, in order.")
    st.dataframe(pd.DataFrame(c.audit()), hide_index=True, use_container_width=True)