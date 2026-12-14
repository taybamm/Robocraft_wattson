"""Look of the dashboard only: colours, header, logo and tags. No logic lives here."""
import html

import streamlit as st

_BOLT = ('<svg viewBox="0 0 64 64" width="{s}" height="{s}" fill="none" stroke="#4ADE80" stroke-width="3" '
         'stroke-linejoin="round" stroke-linecap="round" aria-hidden="true">'
         '<path d="M37 6 14 36h16l-4 22 24-32H33z"/><path d="M8 24C12 10 30 3 46 9M56 40C52 54 34 61 18 55"/></svg>')

_WAVES = ('<svg class="waves" viewBox="0 0 600 160" preserveAspectRatio="none" fill="none" aria-hidden="true">'
          '<path d="M0 140C160 150 250 40 600 30" stroke="#22C55E" stroke-width="2"/>'
          '<path d="M0 155C200 160 300 80 600 70" stroke="#4ADE80" stroke-width="1"/>'
          '<path d="M80 160C260 130 380 120 600 118" stroke="#15803D" stroke-width="1"/>'
          '<path d="M470 118C462 70 500 46 548 48C548 92 522 116 470 118ZM470 118 526 70" '
          'stroke="#4ADE80" stroke-width="2"/></svg>')

_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Exo+2:wght@400;500;600;700;800&display=swap');
.stApp { background: radial-gradient(1000px 500px at 85% -5%, #12336e 0%, transparent 60%), #071026; }
.stApp, .stApp p, .stApp button, .stApp input, .stApp h1, .stApp h2, .stApp h3 { font-family: 'Exo 2', sans-serif; }
header[data-testid="stHeader"] { background: transparent; }
.hero { display: flex; align-items: center; gap: 20px; position: relative; overflow: hidden; padding: 26px 30px; border-radius: 18px; border: 1px solid #247a47;
        background: linear-gradient(110deg, #0d2150, #0a1836); box-shadow: 0 0 24px rgba(34,197,94,.28); }
.hero h1 { position: relative; z-index: 1; margin: 0; padding: 0; font-size: 2.1rem; font-weight: 800;
           color: #ecfdf3; text-shadow: 0 0 18px rgba(74,222,128,.55); }
.hero p { position: relative; z-index: 1; margin: 6px 0 0; color: #a7e3bd; }
.waves { position: absolute; right: 0; top: 0; width: 55%; height: 100%; opacity: .75;
         filter: drop-shadow(0 0 6px #22c55e); }

.hero .logo { position: relative; z-index: 1; filter: drop-shadow(0 0 8px #22c55e); }

.tag { display: inline-block; padding: 3px 12px; margin: 0 6px 8px 0; border-radius: 999px; font-size: .8rem;
       font-weight: 600; border: 1px solid var(--c); color: var(--c); box-shadow: 0 0 9px -2px var(--c); }
.blue { --c: #5eead4; } .amber { --c: #ffc857; } .green { --c: #4ade80; } .violet { --c: #b7a0ff; }

[class*="st-key-card"] { background: rgba(16,36,80,.65); border-radius: 16px; border-color: #247a47 !important;
                         box-shadow: 0 0 18px rgba(34,197,94,.18); }
[data-testid="stMetricValue"] { color: #86efac; text-shadow: 0 0 14px rgba(74,222,128,.55); }
.stButton button { border-radius: 10px; border: 1px solid #2f9e5c; background: #0f2657; color: #ecfdf3; }
.stButton button:hover { border-color: #4ade80; box-shadow: 0 0 14px #22c55e; color: #fff; }
.stButton button[data-testid="stBaseButton-primary"] { background: #15803d; box-shadow: 0 0 14px rgba(34,197,94,.7); }
[data-testid="stDataFrame"] { border: 1px solid #247a47; border-radius: 12px; overflow: hidden; }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentInfo"]) { background: rgba(34,197,94,.12); }
[data-testid="stAlertContentInfo"], [data-testid="stAlertContentInfo"] p,
[data-testid="stAlertContentInfo"] span { color: #a7f3c4; }
</style>
"""


def tag(text: str, colour: str = "blue") -> str:
    return f'<span class="tag {colour}">{html.escape(str(text))}</span>'


def apply() -> None:
    """Call once, right after set_page_config."""
    st.markdown(_CSS, unsafe_allow_html=True)
    st.markdown(f'<div class="hero">{_WAVES}<div class="logo">{_BOLT.format(s=68)}</div><div><h1>Wattson: energy agent for the computer labs</h1>'
                '<p>Smarter decisions, less wasted energy.</p></div></div>', unsafe_allow_html=True)


def status_colours(table):
    """Colour the status column of the decided requests."""
    colours = {"executed": "#52e5a3", "rejected": "#ff7b8a", "expired": "#ffc857",
               "approved_not_executed": "#b7a0ff"}
    return table.style.map(lambda v: f"color: {colours.get(v, '#ecfdf3')}; font-weight: 700", subset=["status"])