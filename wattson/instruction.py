"""Turn a typed instruction into extra sessions that code can check.

Claude only READS the sentence. The times are validated here, and nothing is executed.
The API key is read by the SDK from ANTHROPIC_API_KEY; it is never stored by this module.
"""
import json
import re

from wattson import config
from wattson.llm_planner import DEFAULT_MODEL

SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["extra_sessions"],
    "properties": {"extra_sessions": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["start", "end", "type"],
        "properties": {"start": {"type": "string"}, "end": {"type": "string"},
                       "type": {"type": "string", "enum": ["class", "exam", "other"]}}}}},
}

SYSTEM = ("Extract extra lab sessions from the instruction. Use 24-hour HH:MM times. The labs are open 08:00 to 16:00, "
          "so '2pm' is 14:00. If no end time is given, set end to an empty string. Never invent a session. "
          "If none is mentioned, return an empty list.")


def minutes(text: str) -> int:
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", text.strip())
    if not m:
        raise ValueError(f"not a valid time: {text!r}")
    return int(m[1]) * 60 + int(m[2])


def check(sessions: list[dict]) -> list[dict]:
    """Code, not Claude, decides what counts as a valid session."""
    close = config.CLOSE_HOUR * 60
    result = []
    for s in sessions:
        start = minutes(s["start"])
        end = minutes(s["end"]) if s["end"].strip() else close     # no end time: protect until closing
        if not config.OPEN_HOUR * 60 <= start < end <= close:
            raise ValueError(f"session {s['start']} to {s['end'] or 'closing'} is outside opening hours or reversed")
        result.append({"start": f"{start // 60:02d}:{start % 60:02d}", "end": f"{end // 60:02d}:{end % 60:02d}",
                       "type": s["type"], "end_assumed": not s["end"].strip()})
    return result


def read_instruction(goal: str, client=None) -> list[dict]:
    if client is None:
        import anthropic
        client = anthropic.Anthropic()
    response = client.messages.create(
        model=DEFAULT_MODEL, max_tokens=4000, system=SYSTEM,
        output_config={"format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": goal}])
    if response.stop_reason != "end_turn":
        raise ValueError(f"Claude did not finish the answer ({response.stop_reason})")
    text = "".join(b.text for b in response.content if b.type == "text")
    return check(json.loads(text)["extra_sessions"])
