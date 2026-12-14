<div align="center">

# ⚡ Wattson

### A context-aware AI agent for energy management in university computer laboratories

**Intelligent energy management, without disrupting education.**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Claude](https://img.shields.io/badge/LLM-Claude-D97757)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)
![Streamlit](https://img.shields.io/badge/Dashboard-Streamlit-FF4B4B?logo=streamlit&logoColor=white)
![Tests](https://img.shields.io/badge/tests-153%20passing-brightgreen)
![Safety violations](https://img.shields.io/badge/safety%20violations-0-brightgreen)
![Mode](https://img.shields.io/badge/mode-simulation%20only-blue)

**RoboCraft 2.0 · Track: Green Economy & Energy**

</div>

---

> **Simulation notice.** Wattson is a software-only prototype. Every PC, state transition, approval, wake-up and energy-saving action is **virtual**. No physical computer is monitored or controlled, and every figure in this document is labelled *simulated*, *estimated*, *assumed* or *real published data*.

## At a glance

<div align="center">

| 🔋 Net saving | 🛡️ Safety violations | 🎓 PCs ready for class | 👤 Manual shutdowns |
|:---:|:---:|:---:|:---:|
| **25.9 kWh / week**<br/>(26.1% over 12 weeks) | **0**<br/>vs 180 for a timer on the same PCs | **800** not ready<br/>vs 7,051 for a timer | **−71%**<br/>336 → 97 per week |

*Simulated, seed 2026, including Wattson's own energy use. Violations and readiness are 12-week totals; manual shutdowns are from the 7-day Claude run.*

</div>

---

## Table of contents

- [The problem](#the-problem)
- [The solution](#the-solution)
- [How it works](#how-it-works)
- [Safety model](#safety-model)
- [Results](#results)
- [Forecasting](#forecasting)
- [Quick start](#quick-start)
- [Project structure](#project-structure)
- [Data, assumptions and labels](#data-assumptions-and-labels)
- [Honest limitations](#honest-limitations)
- [Testing](#testing)
- [Attribution and licence](#attribution-and-licence)

---

## The problem

Across six university computer labs (166 virtual PCs in the prototype), classes are scheduled in only **21.5% of opening hours** (08:00–16:00, Sunday–Thursday). Between classes, nothing manages the idle PCs: students decide whether to switch off, and a technician shuts every machine down by hand at the end of the day. Electricity is not metered per lab, so the waste stays invisible.

Fixed timers do not solve this. A timer cannot tell whether a lecture, an exam or a long task is running, and a PC that sleeps in the middle of a class is worse than the energy it saved.

## The solution

Wattson is an **LLM-planned, policy-governed** agent. The LLM reads the timetable and device status, then *proposes* one action per PC with a reason. A deterministic Python safety layer reviews every proposal and has the final word. Risky cases go to a human.

| Principle | What it means |
|---|---|
| **The LLM proposes, code decides** | The model can never override the safety policy. |
| **Human in the loop** | Class C actions need a named supervisor's approval, valid for one hour. |
| **Revalidate before acting** | State, timetable and policy are re-checked immediately before every action. |
| **Fail safe** | Unknown, stale or conflicting data means no action. |
| **Everything is auditable** | Each proposal, verdict, approval and action is written to an audit log. |
| **Green by design** | Deterministic decisions (such as the 16:00 end-of-day plan) use plain code, not LLM calls. |

## How it works

```mermaid
flowchart LR
    subgraph T[Read-only tools]
        T1[read_lab_schedule]
        T2[get_pc_status]
        T3[query_usage_history]
        T4[forecast_lab_demand]
        T5[estimate_energy_impact]
    end

    T --> P["Planner<br/>Claude (LLM) or Rule planner"]
    P -->|JSON plan: one action + reason per PC| S{"Safety policy<br/>Classes A-D<br/>plain Python"}

    S -->|Class A / B: allowed| R[Revalidate]
    S -->|Class C| H["Human approval<br/>valid 1 hour"]
    S -->|Class D / unsafe| X[Blocked, logged]

    H -->|approved| R
    H -->|rejected or expired| X

    R --> E["Execute<br/>(virtual PC)"]
    E --> V[Verify state, retry wakes]
    V --> L[("Audit log<br/>and daily report")]
    X --> L
```

<details>
<summary><b>Phase 1 design: data flow diagram</b></summary>
<br/>

<p align="center"><img src="peperwork/work_flow.jpg" alt="Wattson Level 1 data flow: six processes, three data stores, four external parties" width="800"/></p>

</details>

**Daily cycle**

1. **07:00 day plan.** For every lab, the planner reads the schedule and PC inventory and returns a JSON plan: `idle_action` (`SHUTDOWN`, `SLEEP`, `KEEP_ACTIVE`, `LEAVE_UNCHANGED`), `wake_before_use`, and a `reason`.
2. **Policy review.** Each proposal is classified and checked. Bad plan entries (unknown PC, invalid action, duplicate) are dropped. A PC missing from the plan is left unchanged.
3. **Approval.** Class C requests show the PC, its state, schedule context, the proposed action, the reason and the estimated saving. A technician approves or rejects, and the name goes in the log.
4. **Execute and verify.** Wake-on-LAN commands are verified and retried up to three times, after which the technician gets an alert.
5. **16:00 end-of-day plan.** Deterministic code proposes a shutdown for every PC still on. This cuts the technician's manual shutdowns from 336 to 97 per week with Claude's plans (−71%).
6. **Daily report.** Energy per lab, what was proposed, allowed, approved and executed, plus alerts.

**Planners.** Both produce the same plan shape.

| Planner | How it works | Needs |
|---|---|---|
| `RulePlanner` | Deterministic. Shuts down PCs with verified Wake-on-LAN (Class B), puts the others to sleep (Class A). | Nothing, runs offline |
| `LLMPlanner` | Claude (default `claude-haiku-5-5`) calls read-only tools, then returns the plan as schema-constrained JSON. Falls back to `RulePlanner` on refusal, error or invalid output. | API access |

`llm-live` records every plan in `data/llm_plans/`. `llm-replay` reuses the recordings with no network and no cost, so a demo can be repeated for free.

## Safety model

| Class | Situation | Outcome |
|---|---|---|
| **A** | Idle PC | **Sleep**, with a wake before the next session. No approval needed. |
| **B** | Idle PC with *verified* Wake-on-LAN | **Shutdown** with a remote wake scheduled. No approval needed. |
| **C** | Idle PC without verified Wake-on-LAN, or a long interruptible task | Shutdown **request**: human approval required, expires after one hour. |
| **D** | PC in use, locked or protected, updating, or a lecture or exam running | **No action.** Admin PCs are always Class D. |
| — | Unknown, stale or conflicting status | **No action**, and the PC is flagged in the report. |

Non-interruptible tasks stay blocked **even after approval**. Order of checks: data reliability → Class D conditions → action-specific rules → approval.

**Independent violation counter.** Safety violations are counted separately from the policy's own verdicts. The counter inspects every executed sleep or shutdown: during a class, on an admin or protected PC, on a PC in use, on unreliable status, or a Class C shutdown without a valid approval. A test plants a violation on purpose to prove the counter catches it, and the same counter finds 1,188 violations for a naive timer.

## Results

All results are **simulated**: seed 2026, same timetable, same PCs left on, same telemetry faults in every arm. Wattson's totals include its own energy (10 W host, plus estimated LLM energy where applicable).

### Twelve weeks (60 working days)

| Arm | Net saving | Safety violations | PCs not ready at class start | Approval requests |
|---|---:|---:|---:|---:|
| No control (today) | 0 | 0 | 5,307 | 0 |
| Fixed timer, every PC | 394.98 kWh (33.1%) | **1,188** | 7,363 | 0 |
| Fixed timer, same PCs as Wattson | 309.10 kWh (25.9%) | 180 | 7,051 | 0 |
| Wattson v1 (per-step rules) | 306.08 kWh (25.6%) | 0 | 903 | 605 |
| **Wattson (day plans)** | **311.20 kWh (26.1%)** | **0** | **800** | **0** |

Wattson saves about the same energy as a timer on the same PCs. **The difference is safety and readiness**: zero violations against 180, and 800 PCs not ready at class start against 7,051. The timer's higher headline saving on *every* PC comes mostly from sleeping instructor and protected PCs that are modelled as idle all day, which in reality are being used.

- **Weekly average: 25.9 kWh** (range 23.3–28.4), with zero violations in every week.
- **Week 1 is the best of the twelve.** The 12-week mean is the figure to quote.

### Robust across seeds

| Seed | Wattson saving | Timer (same PCs) saving | Wattson violations | Timer violations |
|---:|---:|---:|---:|---:|
| 2026 | 311.2 kWh | 309.1 kWh | 0 | 180 |
| 1 | 322.1 kWh | 318.6 kWh | 0 | 203 |
| 2 | 310.7 kWh | 307.9 kWh | 0 | 184 |
| 3 | 318.3 kWh | 315.0 kWh | 0 | 157 |
| 4 | 324.8 kWh | 321.2 kWh | 0 | 188 |

### Real Claude run (7 days, `claude-haiku-5-5`)

| Metric | Value |
|---|---|
| Plans / API calls / tokens | 30 / 60 / 284,784 |
| Net saving | 28.25 kWh (27.7%) |
| Safety violations / approval requests | 0 / 0 |
| Estimated LLM energy | 0.142 kWh (0.5% of the saving) |

Claude independently reached the same strategy as the rule planner (shutdown with Wake-on-LAN, sleep otherwise, wake 15 minutes before class) and attached a checkable reason to every PC. In this simulation the LLM adds **explained plans and flexibility, not extra kWh**: the timetable alone sets demand. The 12-week tables use the rule planner, and the policy, execution and violation counter are identical for both planners.

### Estimated impact per semester

About **415 kWh, 50–63 JD and 214 kg CO₂** per 16-week semester, based on the simulated 25.9 kWh/week, an electricity price of 0.120–0.152 JD/kWh and a grid factor of 0.516 kg CO₂/kWh.

## Forecasting

`forecast_lab_demand(lab_id, day, demand)` returns three candidate 24-hour forecasts, backtests each on the lab's own recent history (rolling origin, no leakage), and selects the best:

| Forecaster | nMAE on the 6 simulated labs (35 scored days per lab) |
|---|---:|
| BDG2-trained model | 0.890 |
| Naive (same hour last week) | 0.145 |
| **4-week profile** | **0.129** (better than naive on 126 of 210 lab-days) |

On real buildings the BDG2 model does what it was built for. In a backtest on 30 randomly chosen education meters (weekdays, March–May 2017), it beat the same-hour-last-week baseline in about 64% of roughly 650 meter-days.

The BDG2 model works on whole buildings but **fails on labs because of domain shift, not overfitting**: lab load follows a Sunday–Thursday timetable and drops to exactly zero overnight, while real buildings keep a base load. Wattson therefore never trusts a single forecaster on a new domain. `experiments/forecast_domain_shift.py` explores a pooled, timetable-aware model, which is the method to retrain once real lab meter data exists.

## Quick start

**Requirements:** Python 3.12 and, for live LLM plans, an Anthropic API key. All other features run offline.

```bash
# 1. Create and activate a virtual environment
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS / Linux

# 2. Install
python -m pip install -r requirements-llm.txt   # or requirements.txt for core only

# 3. Verify
python -m pytest -q
```

Run everything from the project root.

| Goal | Command |
|---|---|
| Generate the synthetic timetable | `python -m wattson.timetable` |
| Simulate one week | `python -m wattson.simulator --days 7` |
| Day plans, offline | `python -m wattson.simulator --days 7 --planner rule` |
| Day plans, recorded Claude week (free) | `python -m wattson.simulator --days 7 --planner llm-replay` |
| Day plans, live Claude | `python -m wattson.simulator --days 7 --planner llm-live` |
| Three-way comparison | `python -m wattson.compare --days 7 --planner llm-replay` |
| Daily reports and alerts | `python -m wattson.report --planner llm-replay` |
| 12-week SQLite dataset | `python -m wattson.dataset` |
| Seed robustness check | `python -m wattson.seed_check` |
| Forecast validation | `python -m wattson.forecast_tool --days 63` |
| **Dashboard** | `python -m streamlit run dashboard/app.py` |
| **API** (docs at `/docs`) | `python -m uvicorn wattson.api:app --port 8000` |

Live mode reads credentials from `ant auth login` or the `ANTHROPIC_API_KEY` environment variable. The code never reads, stores or prints the key.

### Dashboard

| Tab | What it shows |
|---|---|
| **Approvals** | Pending Class C requests with Approve and Reject, a "student logs in" event, and a demo clock to show expiry |
| **Day plans (Claude)** | Recorded plans per model, date and lab, with the reason for each PC |
| **Daily report** | Each day's report, alerts, and the 12-week weekly results |
| **Comparison** | The three-way table and charts |
| **Audit log** | Every proposal, policy decision, human answer and virtual action |

The dashboard makes no API calls and controls no real computer.

## Project structure

```text
Robocraft_Wattson_v2/
├── wattson/                  # Core package
│   ├── config.py             #   Labs, inventory, opening hours
│   ├── sim_config.py         #   Power, approval and wake parameters
│   ├── timetable.py          #   Seeded synthetic timetable generator
│   ├── virtual_lab.py        #   Virtual PCs
│   ├── simulator.py          #   15-minute simulation and rule agent
│   ├── policy.py             #   Deterministic safety policy (Classes A-D)
│   ├── llm_planner.py        #   RulePlanner and Claude LLMPlanner
│   ├── forecast_tool.py      #   Backtested forecasting tool
│   ├── approval_center.py    #   Human approval workflow (SQLite)
│   ├── virtual_workflow.py   #   Approval, expiry and audit events
│   ├── compare.py            #   Three-way comparison
│   ├── report.py             #   Daily reports and alerts
│   ├── dataset.py            #   60-day SQLite dataset
│   ├── seed_check.py         #   Seed robustness check
│   └── api.py                #   FastAPI service
├── dashboard/app.py          # Streamlit dashboard
├── src/forecast.py           # BDG2 forecasting model interface
├── models/                   # Trained forecasting model
├── experiments/              # Domain-shift research
├── notebooks/                # Forecasting experiments
├── data/                     # BDG2, synthetic timetable, simulation outputs, LLM plans, reports
├── tests/                    # Pytest suite
└── peperwork/                # Proposal, workflow diagram, judge Q&A
```

## Data, assumptions and labels

| Source | Label | Used for |
|---|---|---|
| BDG2: Building Data Genome Project 2 (Miller et al., 2020) | Real, open published data (buildings outside Jordan, 2016–2017) | Training and validating the forecasting method |
| Lab timetable | **Synthetic**, generated by the team | Class times. Only the observed weekly hours per lab are reproduced. No university record is copied |
| Lab states, energy, approvals | **Simulated** | Running the agent and measuring savings |
| Idle 20 W, sleep −95% | Estimate (PNNL-SA-160987, 2021) | Energy model |
| Active 60 W, host 10 W, LLM 0.5 Wh per 1,000 tokens | Team assumption | Energy model |

No personal data of identifiable people is used. Sessions carry generic codes (`SYN-7419-01`), with no course names or instructors.

## Honest limitations

We state these before anyone has to find them.

- **Nothing is measured.** All savings come from a simulation with stated assumptions. No real lab PC was tested, and the real sleep and wake test on a team-owned laptop is still pending.
- **The baseline is conservative.** All PCs are off outside opening hours, so no saving is claimed at night or on weekends.
- **Claude ran one real week.** The 12-week and multi-seed results use the rule planner. Safety logic is identical for both.
- **Claude did not call the forecast or usage-history tools** in the recorded plans, because the timetable alone sets demand in this simulation. The tools are validated and available, but unused.
- **The BDG2 model does not transfer to labs.** The tool selects a better forecaster per lab instead.
- **The inventory is approximate.** 26–28 student PCs per lab follows a verbal count from lab staff.

## Testing

```bash
python -m pytest -q        # 153 tests, no network or API key needed
```

The suite covers inventory, the synthetic timetable, the full-week simulation, every policy class and edge case, approval expiry and persistence, virtual-only execution, the forecasting tool, the LLM planner with a stub client (tool calls, structured output, record and replay, refusal fallback), the independent violation counter, the three-way comparison, daily reports and the API.

## Attribution and licence

Forecasting data comes from the **Building Data Genome Project 2**: Miller, C., Kathirgamanathan, A., Picchetti, B., et al. *The Building Data Genome Project 2, energy meter data from the ASHRAE Great Energy Predictor III competition.* Scientific Data 7, 368 (2020). [doi:10.1038/s41597-020-00712-x](https://doi.org/10.1038/s41597-020-00712-x), licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/legalcode). Derived data stays under CC BY-SA 4.0. See [`data/BDG2_ATTRIBUTION.md`](data/BDG2_ATTRIBUTION.md).

---

<div align="center">

**Wattson** · RoboCraft 2.0 · Green Economy & Energy

*The LLM proposes. The policy decides. A human approves the risky ones.*

</div>
