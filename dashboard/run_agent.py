"""Run agent tab. Step 3: Claude reads the instruction, the policy checks each PC, a person approves Class C."""
from datetime import date, time

import pandas as pd
import streamlit as st

from wattson import config, sim_config
from wattson.instruction import read_instruction
from wattson.plan_check import RUN_DB, check_lab, schedule_with, start_run
from wattson.approval_center import ApprovalCenter
from wattson.schedule import LabSchedule


def render() -> None:
    st.subheader("Give Wattson a goal")
    goal = st.text_area("Instruction", placeholder="Save energy today, but there is an extra exam at 14:00")

    left, right = st.columns(2)
    lab = left.selectbox("Lab", config.LAB_IDS, key="run_lab")
    day = right.date_input("Date", value=date.fromisoformat(sim_config.SIM_START_DATE), key="run_date")

    sessions = LabSchedule.from_csv().sessions_on(lab, day)
    times = ", ".join(f"{s // 60:02d}:{s % 60:02d} to {e // 60:02d}:{e % 60:02d}" for s, e in sessions)
    st.caption(f"Timetabled classes that day: {times or 'none'}")

    if st.button("Run agent", type="primary", icon=":material/play_arrow:"):
        if not goal.strip():
            st.warning("Type an instruction first.")
            st.session_state.pop("request", None)
        else:
            st.session_state.pop("request", None)
            try:
                with st.spinner("Claude is reading your instruction..."):
                    extra = read_instruction(goal.strip())
            except Exception as exc:          # no key, no credit, no internet or unclear times: do nothing
                st.error(f"Could not read the instruction, so nothing was planned. {type(exc).__name__}: {exc}")
            else:
                st.session_state["request"] = {"goal": goal.strip(), "lab": lab, "date": day.isoformat(),
                                               "extra_sessions": extra}

    if st.button("Test with an example exam (no Claude, free)"):
        st.session_state["request"] = {"goal": "Example typed into the code, not read by Claude", "lab": lab,
                                       "date": day.isoformat(), "extra_sessions": [
                                           {"start": "14:00", "end": "16:00", "type": "exam"}]}

    if "request" in st.session_state:
        st.write("What Claude understood (nothing has been executed):")
        st.json(st.session_state["request"])
        show_check(st.session_state["request"])


def show_check(request: dict) -> None:
    st.subheader(f"Safety check for lab {request['lab']} on {request['date']}")
    at = st.time_input("Check the lab at", value=time(12, 30), step=900, key="run_time")
    rows = check_lab(request["lab"], date.fromisoformat(request["date"]), at, request["extra_sessions"])
    table = pd.DataFrame(rows)

    allowed, person, blocked = st.columns(3)
    allowed.metric("Allowed", int((table.verdict == "ALLOW").sum()))
    person.metric("Needs a person", int((table.verdict == "REQUIRE_APPROVAL").sum()))
    blocked.metric("Blocked", int((table.verdict == "NO_ACTION").sum()))
    st.dataframe(table, hide_index=True, use_container_width=True)
    st.caption("Assumed: PCs are on and idle, except 02 and 03 (long task, may be interrupted) and 04 "
               "(long task, must not be interrupted). Proposals follow a fixed rule. This table executes nothing.")
    show_approvals(request, at)


def show_approvals(request: dict, at: time) -> None:
    st.subheader("Approval")
    day = date.fromisoformat(request["date"])
    run = f"{request}|{at}"
    if st.button("Start: carry out allowed actions and ask me about the rest", type="primary"):
        start_run(request["lab"], day, at, request["extra_sessions"])
        st.session_state["run"] = run
    if st.session_state.get("run") != run:
        st.caption("Nothing has been started for this request and time.")
        return

    center = ApprovalCenter(db_path=RUN_DB, schedule=schedule_with(request["lab"], day, request["extra_sessions"]))
    executed = sum(e["event"] == "virtual_action_executed" for e in center.audit())
    st.write(f"Virtual actions carried out so far: **{executed}**")

    pending = center.requests("pending")
    st.write(f"Waiting for your decision: **{len(pending)}**")
    for r in pending:
        with st.container(border=True, key="card_run_" + r["pc_id"]):
            st.markdown(f"**{r['action']} PC {r['pc_id']}** ({r['pc_state']})")
            st.write(r["reason"])
            yes, no, login = st.columns(3)
            if yes.button("Approve", key="run_ok" + r["pc_id"], type="primary"):
                center.decide(r["request_id"], True, "Lab technician"); st.rerun()
            if no.button("Reject", key="run_no" + r["pc_id"]):
                center.decide(r["request_id"], False, "Lab technician"); st.rerun()
            if login.button("Student logs in", key="run_in" + r["pc_id"]):
                center.student_logs_in(r["pc_id"]); st.rerun()

    for r in center.requests():
        if r["status"] != "pending":
            st.write(f"{r['pc_id']}: {r['outcome']}")
    with st.expander("Audit log of this run"):
        st.dataframe(pd.DataFrame(center.audit()), hide_index=True, use_container_width=True)