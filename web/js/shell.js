// Shared pieces of every dashboard page: the sidebar, the logo, small formatting helpers.
import { api } from "./api.js";

let lensId = 0;
export function lens(size = 24) {
  const id = "lc" + ++lensId;
  return `<svg class="lens" style="width:${size}px;height:${size}px" viewBox="0 0 40 40" aria-hidden="true"><defs><clipPath id="${id}"><circle cx="16" cy="16" r="10.6"/></clipPath></defs><g clip-path="url(#${id})"><rect y="17.5" width="40" height="20" fill="#B8D56B"/><rect y="17.5" width="40" height="1.6" fill="#E3F2B4"/></g><circle cx="16" cy="16" r="12.6" fill="none" stroke="currentColor" stroke-width="2.6"/><line x1="25.4" y1="25.4" x2="36" y2="36" stroke="currentColor" stroke-width="4.2" stroke-linecap="round"/></svg>`;
}
export const brand = (size) => `<a class="brand" href="index.html" aria-label="Wattson, home">WATTS${lens(size)}N</a>`;

// each page is a "case file" card: a small drawing of what is inside, its name and one line
const ICON = {
  home: '<circle cx="12" cy="10" r="7" fill="none"/><rect x="7" y="10" width="10" height="5" class="on"/><path d="M17.5 15.5l5 5" class="ln"/>',
  overview: '<rect x="2" y="3" width="6" height="6" rx="1.5"/><rect x="11" y="3" width="6" height="6" rx="1.5" class="on"/><rect x="20" y="3" width="6" height="6" rx="1.5"/><rect x="2" y="12" width="6" height="6" rx="1.5" class="on"/><rect x="11" y="12" width="6" height="6" rx="1.5"/><rect x="20" y="12" width="6" height="6" rx="1.5" class="on"/>',
  approvals: '<circle cx="14" cy="11" r="8.5" fill="none"/><path d="M10 11.2l2.8 2.8 5.4-5.6" fill="none" class="ln"/>',
  plans: '<rect x="3" y="3" width="22" height="16" rx="2.5" fill="none"/><path d="M7 8h10M7 12h14M7 16h7" class="ln"/>',
  report: '<rect x="5" y="4" width="18" height="15" rx="3" fill="none"/><rect x="25" y="9" width="2" height="5" rx="1"/><rect x="8" y="7" width="9" height="9" rx="1.5" class="on"/>',
  audit: '<circle cx="12" cy="10" r="6.5" fill="none"/><path d="M17 15l6 6" class="ln"/><path d="M9 10h6" class="ln"/>',
};
const PAGES = [
  ["index.html", "Home", "Meet Wattson, see the evidence", "home"],
  ["run.html", "Run agent", "Type a goal, you approve", "plans"],
  ["overview.html", "Overview", "Labs hour by hour", "overview"],
  ["approvals.html", "Approvals", "Decisions waiting for you", "approvals"],
  ["plans.html", "Day plans", "What Wattson planned", "plans"],
  ["report.html", "Daily report", "Energy saved each day", "report"],
  ["audit.html", "Audit log", "Every step, in order", "audit"],
];

export function shell(foot = "All values are simulated. Virtual PCs only.") {
  const here = location.pathname.split("/").pop() || "overview.html";
  const side = document.getElementById("side");
  const i = PAGES.findIndex(([h]) => h === here);
  side.innerHTML = `<div class="bar-top">${brand()}<span class="foot">${foot}</span></div>
    <nav class="files" aria-label="Pages">${PAGES.map(([href, label, hint, ic], k) =>
      `<a class="file" href="${href}"${href === here ? ' aria-current="page"' : ""}>
         <span class="no">${k + 1}</span>
         <svg viewBox="0 0 28 22" aria-hidden="true">${ICON[ic]}</svg>
         <b>${label}${href === "approvals.html" ? '<span class="count" id="badge"></span>' : ""}</b><small>${hint}</small></a>`).join("")}</nav>`;
  side.querySelector('[aria-current="page"]')?.scrollIntoView({ inline: "center", block: "nearest" });
  // keys 1-7 open a page; the left and right arrows move to the page before or after
  addEventListener("keydown", (e) => {
    const t = e.target;
    if (e.ctrlKey || e.metaKey || e.altKey || /INPUT|SELECT|TEXTAREA/.test(t.tagName) || t.isContentEditable) return;
    let k = -1;
    if (/^[1-7]$/.test(e.key)) k = +e.key - 1;
    else if (e.key === "ArrowRight" && i >= 0) k = (i + 1) % PAGES.length;
    else if (e.key === "ArrowLeft" && i >= 0) k = (i + PAGES.length - 1) % PAGES.length;
    if (k >= 0 && k !== i) location.href = PAGES[k][0];
  });
  refreshBadge();
}

export async function refreshBadge() {
  try {
    const n = (await api.requests("pending")).length;
    const b = document.getElementById("badge");
    if (b) { b.textContent = n || ""; b.title = n ? `${n} waiting for a decision` : ""; }
  } catch (_) { /* the badge is optional */ }
}

export const $ = (sel, root = document) => root.querySelector(sel);
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const kwh = (v, d = 1) => Number(v).toLocaleString("en", { minimumFractionDigits: d, maximumFractionDigits: d });
export const num = (v) => Number(v).toLocaleString("en");
export const hh = (h) => String(h).padStart(2, "0") + ":00";
export const toMin = (hm) => { const [h, m] = hm.split(":").map(Number); return h * 60 + m; };

export function longDate(iso) {
  return new Date(iso + "T12:00:00").toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });
}
export function shortDate(iso) {
  return new Date(iso + "T12:00:00").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
}

export function fail(where, e) {
  where.innerHTML = `<div class="err">Could not reach the Wattson backend. Is it running? (${esc(e.message)})</div>`;
  console.error(e);
}

// date chips shared by the Overview, Day plans and Daily report pages; remembers the choice in the URL
export function dateChips(el, dates, current, onPick) {
  el.innerHTML = dates.map((d) => `<button class="chip" data-d="${d}" aria-pressed="${d === current}">${shortDate(d)}</button>`).join("");
  el.onclick = (e) => {
    const b = e.target.closest("[data-d]"); if (!b) return;
    el.querySelectorAll(".chip").forEach((c) => c.setAttribute("aria-pressed", c === b));
    const u = new URL(location); u.searchParams.set("date", b.dataset.d); history.replaceState(null, "", u);
    onPick(b.dataset.d);
  };
}
export const param = (k) => new URLSearchParams(location.search).get(k);
