"""Wattson planning layer: one plan per lab per open day (the 07:00 day-plan trigger).

Two planners produce the same plan shape:
  * RulePlanner  - deterministic, offline, no API key needed. Used by tests and as the fallback.
  * LLMPlanner   - Claude (Anthropic API) with read-only tools; returns a JSON plan.

Whatever a planner returns is only a PROPOSAL. Every action still goes through wattson.policy
(review_proposal + revalidation) before the virtual executor applies it; the LLM cannot override the policy.

Live API use: set ANTHROPIC_API_KEY (or run `ant auth login`) and install the optional `anthropic` package.
The key is read by the SDK from the environment; this module never reads, stores or prints it.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

import pandas as pd

from wattson import config, sim_config as sc
from wattson.schedule import LabSchedule
from wattson.virtual_lab import VirtualPC

PLAN_TIME = timedelta(hours=7)                     # proposal: day plan at 07:00
IDLE_ACTIONS = ("SHUTDOWN", "SLEEP", "KEEP_ACTIVE", "LEAVE_UNCHANGED")
DEFAULT_MODEL = "claude-haiku-5-5"   # fits the proposal's $0-10/month; Opus costs about 40x more
PLAN_CACHE_DIR = config.DATA_DIR / "llm_plans"
MAX_TOOL_ROUNDS = 8

# Team assumption (no vendor publishes per-token energy): energy of one LLM call per 1,000 tokens processed.
# Reported as "estimated"; the comparison also shows the result at 10x this value.
LLM_WH_PER_1K_TOKENS = 0.5


class PlannerError(RuntimeError):
    """The planner could not produce a usable plan (the caller falls back to RulePlanner).
    fatal=True: the API itself failed (no client, auth, bad request...), so later calls would fail too."""

    def __init__(self, message: str, fatal: bool = False):
        super().__init__(message)
        self.fatal = fatal


@dataclass(frozen=True)
class PlanEntry:
    pc_id: str
    idle_action: str                 # what to do while the PC is powered on and idle
    wake_before_use: bool            # wake it before its next scheduled class
    reason: str


@dataclass
class LabPlan:
    lab_id: str
    day: date
    entries: dict[str, PlanEntry]
    source: str                      # "rule" | "llm" | "llm_replay" | "rule_fallback"
    summary: str = ""
    issues: list[str] = field(default_factory=list)
    usage: dict = field(default_factory=lambda: {"input_tokens": 0, "output_tokens": 0,
                                                 "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0,
                                                 "calls": 0})
    tool_calls: list[str] = field(default_factory=list)

    @property
    def total_tokens(self) -> int:
        u = self.usage
        return u["input_tokens"] + u["output_tokens"] + u["cache_read_input_tokens"] + u["cache_creation_input_tokens"]


@dataclass
class PlanningContext:
    """Everything a planner may look at for one lab on one day. Read-only."""
    lab_id: str
    day: date
    pcs: list[VirtualPC]
    schedule: LabSchedule
    history: Callable[[], pd.Series] | None = None   # hourly baseline kWh of this lab before `day`

    @property
    def plan_time(self) -> datetime:
        return datetime(self.day.year, self.day.month, self.day.day) + PLAN_TIME


# ================================================================ tools (read-only) ====
def _hhmm(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def read_lab_schedule(ctx: PlanningContext, day: str | None = None) -> dict:
    d = date.fromisoformat(day) if day else ctx.day
    sessions = [{"start": _hhmm(s), "end": _hhmm(e), "activity": act, "students": n,
                 "student_pcs_needed": min(n, config.LABS[ctx.lab_id]["student_pcs"])}
                for s, e, n, _course, _section, act in ctx.schedule.session_details_on(ctx.lab_id, d)]
    open_day = d.strftime("%A") in config.OPEN_DAYS
    return {"lab_id": ctx.lab_id, "date": d.isoformat(), "weekday": d.strftime("%A"), "open_day": open_day,
            "opening_hours": f"{config.OPEN_HOUR:02d}:00-{config.CLOSE_HOUR:02d}:00" if open_day else "closed",
            "sessions": sessions, "label": "synthetic timetable"}


def get_pc_status(ctx: PlanningContext) -> dict:
    pcs = [{"pc_id": p.pc_id, "role": p.role, "protected": p.is_protected, "admin": p.is_admin_pc,
            "wake_on_lan_verified": p.wol_verified} for p in ctx.pcs]
    return {"lab_id": ctx.lab_id, "as_of": ctx.plan_time.isoformat(timespec="minutes"),
            "power_state_at_plan_time": "all PCs are off before opening (staff shut them down at 16:00)",
            "during_the_day": "students switch PCs on; some are left on idle after use",
            "pcs": pcs, "label": "simulated inventory"}


def query_usage_history(ctx: PlanningContext, days: int = 7) -> dict:
    hist = ctx.history() if ctx.history else pd.Series(dtype=float)
    if hist is None or hist.empty:
        return {"lab_id": ctx.lab_id, "days": [], "note": "no history yet (first simulated days)"}
    daily = hist.groupby(hist.index.normalize()).sum().tail(max(1, min(int(days), 28)))
    return {"lab_id": ctx.lab_id, "unit": "kWh per day with no control (baseline)", "label": "simulated",
            "days": [{"date": d.date().isoformat(), "weekday": d.strftime("%A"), "kwh": round(float(v), 3)}
                     for d, v in daily.items()]}


def forecast_demand(ctx: PlanningContext) -> dict:
    from wattson.forecast_tool import ForecastUnavailable, forecast_lab_demand
    hist = ctx.history() if ctx.history else None
    if hist is None or hist.empty:
        return {"available": False, "reason": "no history yet"}
    try:
        out = forecast_lab_demand(ctx.lab_id, ctx.day, hist.to_frame(ctx.lab_id))
    except (ForecastUnavailable, ValueError) as exc:
        return {"available": False, "reason": str(exc)}
    keep = {k: out[k] for k in ("date", "unit", "label", "selected_method", "selected_hourly_kwh",
                                "selected_total_kwh", "history_days")}
    return {"available": True, **keep, "backtest": out["validation"]}


def estimate_energy_impact(action: str, hours: float, pc_count: int = 1) -> dict:
    target = {"SHUTDOWN": sc.SHUTDOWN_POWER_W, "SLEEP": sc.SLEEP_POWER_W,
              "KEEP_ACTIVE": sc.IDLE_POWER_W, "LEAVE_UNCHANGED": sc.IDLE_POWER_W}.get(action)
    if target is None:
        raise ValueError(f"unknown action {action!r}")
    hours, pc_count = max(0.0, float(hours)), max(0, int(pc_count))
    saved = (sc.IDLE_POWER_W - target) * hours * pc_count / 1000
    return {"action": action, "hours": hours, "pc_count": pc_count, "kwh_saved_vs_idle": round(saved, 4),
            "label": "estimated (20 W idle PNNL reference, sleep -95%)"}


TOOLS = [
    {"name": "read_lab_schedule", "strict": True,
     "description": "Scheduled sessions (start, end, activity, student PCs needed) for this lab on a date "
                    "(default: the plan date). Use it for the plan date and, if useful, the next open day.",
     "input_schema": {"type": "object", "properties": {"day": {"type": "string", "description": "YYYY-MM-DD"}},
                      "required": ["day"], "additionalProperties": False}},
    {"name": "get_pc_status", "strict": True,
     "description": "Inventory of every PC in this lab: role, protected, admin, Wake-on-LAN verified.",
     "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}},
    {"name": "query_usage_history", "strict": True,
     "description": "Daily energy of this lab with no control, for the last N simulated days.",
     "input_schema": {"type": "object", "properties": {"days": {"type": "integer"}},
                      "required": ["days"], "additionalProperties": False}},
    {"name": "forecast_lab_demand", "strict": True,
     "description": "Hourly demand forecast for the plan date, with a no-leakage backtest of the ML model "
                    "against the same-hour-last-week baseline. Available after 14 days of history.",
     "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}},
    {"name": "estimate_energy_impact", "strict": True,
     "description": "kWh saved versus leaving PCs idle (20 W) for an action held for some hours.",
     "input_schema": {"type": "object", "properties": {
         "action": {"type": "string", "enum": list(IDLE_ACTIONS)},
         "hours": {"type": "number"}, "pc_count": {"type": "integer"}},
         "required": ["action", "hours", "pc_count"], "additionalProperties": False}},
]

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "pcs": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "pc_id": {"type": "string"},
                "idle_action": {"type": "string", "enum": list(IDLE_ACTIONS)},
                "wake_before_use": {"type": "boolean"},
                "reason": {"type": "string"}},
            "required": ["pc_id", "idle_action", "wake_before_use", "reason"],
            "additionalProperties": False}}},
    "required": ["summary", "pcs"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = f"""You are Wattson, the energy planner for university computer labs (a software-only simulation).
Goal: cut idle electricity use without disrupting teaching.

You plan ONE lab for ONE day at 07:00. Labs open {config.OPEN_HOUR:02d}:00-{config.CLOSE_HOUR:02d}:00, \
Sunday to Thursday; staff shut every PC down at closing, so PCs start the day off. During the day students switch \
PCs on and some are left on idle between classes. Idle PC: 20 W. Sleep: 1 W. Shutdown: 0 W.

For every PC in the lab return:
- idle_action: what to do when the PC is powered on and idle outside a class:
  SHUTDOWN, SLEEP, KEEP_ACTIVE (stay on) or LEAVE_UNCHANGED (do nothing).
- wake_before_use: true if Wattson should wake it {sc.WAKE_LEAD_MINUTES} minutes before a class that needs it.
- reason: one short sentence a technician can check.

A deterministic safety policy reviews every action and you cannot override it. Plan with it, not against it:
- Class A: idle PC -> SLEEP, no approval. A sleeping PC can be woken for the next class.
- Class B: idle PC with verified Wake-on-LAN -> SHUTDOWN, no approval; it can be woken remotely.
- Class C: idle PC WITHOUT verified Wake-on-LAN -> SHUTDOWN needs a human approval (a supervisor's time, \
may be rejected or expire after 1 hour), and the PC then cannot be woken remotely before the next class.
- Class D: admin PCs, protected PCs, PCs in use and any action during a class are forbidden.
- Nothing may sleep or shut down when the wake-up for the next class would already be late.
Classes need student PCs numbered 01 upwards: a class needing N PCs uses PCs 01..N.

Use the tools to read the schedule and PC inventory (and history/forecast if useful), then return the plan as JSON \
with one entry per PC in the inventory, using the exact pc_id values. Prefer the action with the largest safe \
saving that needs no human approval, unless the saving from an approval-gated action is clearly worth it."""


# ================================================================ plan validation ====
def validate_plan(raw: dict, pcs: list[VirtualPC]) -> tuple[dict[str, PlanEntry], list[str]]:
    """Check an untrusted plan. Unknown PCs and bad values are dropped; a PC with no valid entry gets
    LEAVE_UNCHANGED with no wake (the conservative default). Returns (entries, issues)."""
    issues: list[str] = []
    known = {p.pc_id for p in pcs}
    entries: dict[str, PlanEntry] = {}
    items = raw.get("pcs") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        items, _ = [], issues.append("plan has no 'pcs' list")
    for item in items:
        if not isinstance(item, dict):
            issues.append("non-object plan entry dropped"); continue
        pc_id, action = item.get("pc_id"), item.get("idle_action")
        if pc_id not in known:
            issues.append(f"unknown pc_id {pc_id!r} dropped"); continue
        if pc_id in entries:
            issues.append(f"duplicate entry for {pc_id} dropped"); continue
        if action not in IDLE_ACTIONS or not isinstance(item.get("wake_before_use"), bool):
            issues.append(f"invalid action/wake for {pc_id} dropped"); continue
        reason = str(item.get("reason") or "").strip()[:300] or "no reason given"
        entries[pc_id] = PlanEntry(pc_id, action, item["wake_before_use"], reason)
    for pc in pcs:
        if pc.pc_id not in entries:
            issues.append(f"{pc.pc_id} missing from plan: LEAVE_UNCHANGED, no wake")
            entries[pc.pc_id] = PlanEntry(pc.pc_id, "LEAVE_UNCHANGED", False, "not in plan (default)")
    return entries, issues


# ================================================================ planners ====
class RulePlanner:
    """Deterministic planner: shutdown where it needs no approval and the PC can be woken again,
    sleep otherwise; wake every student PC before the classes that need it."""
    name = "rule"

    def plan(self, ctx: PlanningContext) -> LabPlan:
        entries = {}
        for pc in ctx.pcs:
            if pc.is_admin_pc or pc.is_protected:
                entries[pc.pc_id] = PlanEntry(pc.pc_id, "LEAVE_UNCHANGED", False, "protected/admin PC (Class D)")
            elif pc.wol_verified:
                entries[pc.pc_id] = PlanEntry(pc.pc_id, "SHUTDOWN", True,
                                              "Wake-on-LAN verified: shutdown is Class B and it can be woken")
            else:
                entries[pc.pc_id] = PlanEntry(pc.pc_id, "SLEEP", True,
                                              "no verified Wake-on-LAN: sleep (Class A) avoids an approval "
                                              "and keeps the PC wakeable")
        return LabPlan(ctx.lab_id, ctx.day, entries, self.name, "rule plan")


class LLMPlanner:
    """Claude planner. mode: 'live' calls the API (and records every plan to the cache);
    'replay' uses recorded plans only (no network). A failure falls back to RulePlanner and is logged."""

    def __init__(self, mode: str = "replay", model: str = DEFAULT_MODEL, cache_dir: Path = PLAN_CACHE_DIR,
                 effort: str = "medium", client=None, use_fallbacks: bool | None = None):
        if mode not in ("live", "replay"):
            raise ValueError("mode must be 'live' or 'replay'")
        self.mode, self.model, self.cache_dir, self.effort = mode, model, Path(cache_dir), effort
        # Server-side refusal fallback exists for Opus/Sonnet/Fable, not for Haiku 5.5.
        self.use_fallbacks = (not model.startswith("claude-haiku")) if use_fallbacks is None else use_fallbacks
        self._client = client
        self.fallback = RulePlanner()
        self.name = f"llm_{mode}"
        self.disabled_reason: str | None = None
        self._spent: dict = {}

    # ---- cache -------------------------------------------------------------
    def cache_key(self, ctx: PlanningContext) -> str:
        payload = {"model": self.model, "effort": self.effort, "system": SYSTEM_PROMPT, "tools": TOOLS,
                   "schema": PLAN_SCHEMA, "lab": ctx.lab_id, "day": ctx.day.isoformat(),
                   "schedule": read_lab_schedule(ctx), "pcs": get_pc_status(ctx)["pcs"]}
        return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:24]

    def _cache_path(self, ctx) -> Path:
        return self.cache_dir / f"{ctx.lab_id}_{ctx.day.isoformat()}_{self.cache_key(ctx)}.json"

    # ---- public ------------------------------------------------------------
    def plan(self, ctx: PlanningContext) -> LabPlan:
        path = self._cache_path(ctx)
        self._spent = {}
        try:
            if path.exists():
                try:
                    rec = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    raise PlannerError(f"unreadable recorded plan {path.name}: {exc}") from exc
                source = "llm_replay"
            elif self.mode == "replay":
                raise PlannerError(f"no recorded plan for lab {ctx.lab_id} on {ctx.day} (run with --planner llm-live)")
            elif self.disabled_reason:
                raise PlannerError(f"API not called again after an earlier failure: {self.disabled_reason}")
            else:
                try:
                    rec = self._call(ctx)
                except PlannerError as exc:
                    if getattr(exc, "fatal", False):
                        self.disabled_reason = str(exc)   # stop paying for calls that will fail the same way
                    raise
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(rec, indent=1), encoding="utf-8")
                source = "llm"
            raw = rec.get("plan") if isinstance(rec, dict) else None
            entries, issues = validate_plan(raw, ctx.pcs)
            summary = str(raw.get("summary", ""))[:500] if isinstance(raw, dict) else ""
            plan = LabPlan(ctx.lab_id, ctx.day, entries, source, summary, issues, tool_calls=rec.get("tool_calls", []))
            plan.usage.update({k: int(v) for k, v in rec.get("usage", {}).items() if k in plan.usage})
            return plan
        except PlannerError as exc:
            fb = self.fallback.plan(ctx)
            fb.source, fb.issues = "rule_fallback", [str(exc)]
            fb.usage.update(self._spent)                  # tokens of a failed attempt still cost energy
            return fb

    # ---- API ---------------------------------------------------------------
    def _get_client(self):
        if self._client is None:
            try:
                import anthropic
            except ImportError as exc:
                raise PlannerError("the 'anthropic' package is not installed", fatal=True) from exc
            try:
                self._client = anthropic.Anthropic()    # credentials from the environment / `ant auth login`
            except Exception as exc:                    # e.g. no credentials configured
                raise PlannerError(f"cannot create the API client: {type(exc).__name__}", fatal=True) from exc
        return self._client

    def _run_tool(self, ctx, name: str, args: dict) -> dict:
        if name == "read_lab_schedule":
            return read_lab_schedule(ctx, args.get("day") or None)
        if name == "get_pc_status":
            return get_pc_status(ctx)
        if name == "query_usage_history":
            return query_usage_history(ctx, int(args.get("days", 7)))
        if name == "forecast_lab_demand":
            return forecast_demand(ctx)
        if name == "estimate_energy_impact":
            return estimate_energy_impact(args["action"], args["hours"], args.get("pc_count", 1))
        raise ValueError(f"unknown tool {name!r}")

    def _call(self, ctx: PlanningContext) -> dict:
        client = self._get_client()
        messages = [{"role": "user", "content":
                     f"Make the day plan for lab {ctx.lab_id} on {ctx.day.isoformat()} ({ctx.day:%A}). "
                     f"It is {ctx.plan_time:%H:%M}."}]
        usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0,
                 "cache_creation_input_tokens": 0, "calls": 0}
        self._spent = usage                              # visible to plan() if this call fails part-way
        tool_log: list[str] = []
        kwargs = dict(model=self.model, max_tokens=16000, thinking={"type": "adaptive"},
                      output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": PLAN_SCHEMA}},
                      system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
                      tools=TOOLS)
        if self.use_fallbacks:                           # server-side refusal fallback (beta)
            kwargs.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        for _ in range(MAX_TOOL_ROUNDS):
            try:
                response = client.beta.messages.create(messages=messages, **kwargs)
            except Exception as exc:     # API errors, and e.g. TypeError when no credentials are configured
                raise PlannerError(f"API call failed: {type(exc).__name__}: {str(exc)[:300]}", fatal=True) from exc
            usage["calls"] += 1
            for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
                usage[k] += int(getattr(response.usage, k, 0) or 0)
            stop = response.stop_reason
            if stop == "tool_use":
                messages.append({"role": "assistant", "content": response.content})   # keep thinking blocks
                results = []
                for block in response.content:
                    if block.type != "tool_use":
                        continue
                    tool_log.append(block.name)
                    try:
                        out = self._run_tool(ctx, block.name, dict(block.input or {}))
                        results.append({"type": "tool_result", "tool_use_id": block.id,
                                        "content": json.dumps(out, default=str)})
                    except Exception as exc:          # a broken tool must not crash a paid run
                        results.append({"type": "tool_result", "tool_use_id": block.id,
                                        "content": f"Error: {exc}", "is_error": True})
                messages.append({"role": "user", "content": results})
                continue
            if stop == "pause_turn":
                messages.append({"role": "assistant", "content": response.content})
                continue
            if stop != "end_turn":
                raise PlannerError(f"the model stopped with stop_reason={stop!r}")
            text = next((b.text for b in response.content if b.type == "text"), "")
            try:
                plan = json.loads(text)
            except json.JSONDecodeError as exc:
                raise PlannerError(f"plan is not valid JSON: {exc}") from exc
            return {"model": getattr(response, "model", self.model), "lab_id": ctx.lab_id,
                    "date": ctx.day.isoformat(), "plan": plan, "usage": usage, "tool_calls": tool_log,
                    "label": "LLM proposal (not a decision; reviewed by the safety policy)"}
        raise PlannerError(f"no plan after {MAX_TOOL_ROUNDS} rounds")


def llm_energy_kwh(total_tokens: int, wh_per_1k: float = LLM_WH_PER_1K_TOKENS) -> float:
    return total_tokens / 1000 * wh_per_1k / 1000


def make_planner(kind: str | None, model: str | None = None):
    """CLI helper: None/'none' -> legacy per-step agent; 'rule'; 'llm-live'; 'llm-replay'."""
    if kind in (None, "none"):
        return None
    if kind == "rule":
        return RulePlanner()
    if kind in ("llm-live", "llm-replay"):
        return LLMPlanner(mode=kind.split("-")[1], model=model or DEFAULT_MODEL)
    raise ValueError(f"unknown planner {kind!r}")
