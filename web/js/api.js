// Every call the interface makes to the Wattson backend (wattson/api.py) is here, in one place.
// The pages are served by the same FastAPI app (/ui), so BASE is empty. To point the interface at a
// backend somewhere else, set window.WATTSON_API = "http://host:8000" before this file loads.
const BASE = window.WATTSON_API || "";

async function call(method, path, body) {
  const res = await fetch(BASE + path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch (_) { /* not JSON */ }
    throw new Error(`${method} ${path}: ${res.status} ${detail}`);
  }
  return res.json();
}

export const api = {
  // status and the demo clock of the approval center
  health: () => call("GET", "/health"),

  // Class C approvals (a person decides; the policy checks again before acting)
  requests: (status) => call("GET", "/requests" + (status ? `?status=${encodeURIComponent(status)}` : "")),
  approve: (id, decidedBy) => call("POST", `/requests/${encodeURIComponent(id)}/approve`, { decided_by: decidedBy }),
  reject: (id, decidedBy) => call("POST", `/requests/${encodeURIComponent(id)}/reject`, { decided_by: decidedBy }),
  pcs: () => call("GET", "/pcs"),
  audit: () => call("GET", "/audit"),

  // demo controls
  resetDemo: () => call("POST", "/demo/reset"),
  advance: (minutes) => call("POST", "/demo/advance", { minutes }),
  studentLogsIn: (pcId) => call("POST", `/pcs/${encodeURIComponent(pcId)}/student-logs-in`),

  // simulated results (read-only)
  days: () => call("GET", "/days"),
  overview: (date) => call("GET", `/overview/${date}`),
  summary: (date) => call("GET", `/summary/${date}`),
  comparison: () => call("GET", "/comparison"),
  plans: (date, lab) => call("GET", "/plans" + query({ date, lab })),
  alerts: (date) => call("GET", "/alerts" + query({ date })),
};

function query(o) {
  const q = Object.entries(o).filter(([, v]) => v).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");
  return q ? "?" + q : "";
}
