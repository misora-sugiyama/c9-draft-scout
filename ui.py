"""
Presentation for the Streamlit app: one stylesheet and a few HTML building blocks.

The look follows Apple's product pages: white space, large type, one idea per section, and the
detailed tables one click away instead of on screen. Colours and fonts are set in
.streamlit/config.toml; this file adds layout and the custom blocks.
"""
import re
from html import escape

import streamlit as st

CSS = """
<style>
:root {
  --ink: #1d1d1f; --ink-2: #6e6e73; --ink-3: #86868b;
  --tile: #f5f5f7; --line: #d2d2d7; --accent: #0071e3;
  --blue-side: #2f6fdc; --red-side: #d93a3f;
}
[data-testid="stMainBlockContainer"] { max-width: 1080px; padding-top: 3rem; padding-bottom: 6rem; }
header[data-testid="stHeader"] { background: rgba(255, 255, 255, 0.82); backdrop-filter: saturate(180%) blur(20px); }
h1, h2, h3 { letter-spacing: -0.02em; }

.brand { font-size: 1.3rem; font-weight: 600; letter-spacing: -0.015em; color: var(--ink); white-space: nowrap; }

.hero { text-align: center; padding: 3rem 0 1.25rem; }
.hero h1 { font-size: clamp(2.8rem, 7vw, 5rem); font-weight: 700; line-height: 1.04; letter-spacing: -0.035em;
           margin: 0; padding: 0; color: var(--ink); }
.hero p { font-size: clamp(1.1rem, 2.2vw, 1.45rem); color: var(--ink-2); max-width: 40rem; margin: 1rem auto 0;
          line-height: 1.4; }

.section { padding: 4rem 0 1.25rem; }
.section h2 { font-size: clamp(1.9rem, 4.2vw, 2.75rem); font-weight: 700; line-height: 1.08; letter-spacing: -0.03em;
              margin: 0; padding: 0; color: var(--ink); }
.section p { font-size: 1.15rem; color: var(--ink-2); margin: 0.65rem 0 0; max-width: 44rem; line-height: 1.45; }

.tiles { display: grid; grid-template-columns: repeat(var(--cols, 2), minmax(0, 1fr)); gap: 1rem; margin: 0.4rem 0 1rem; }
@media (max-width: 640px) { .tiles { grid-template-columns: 1fr; } }
.tile { background: var(--tile); border-radius: 20px; padding: 1.6rem 1.7rem 1.7rem; }
.tile h3 { font-size: 1rem; font-weight: 600; color: var(--ink-2); margin: 0 0 0.55rem; padding: 0; letter-spacing: 0; }
.tile p { font-size: 1.22rem; line-height: 1.42; margin: 0; color: var(--ink); }
.tile b { font-weight: 600; }

.move { background: var(--tile); border-radius: 24px; padding: 2.2rem 2.4rem 2.3rem; margin: 0.5rem 0 1.2rem; }
.move .label { font-size: 1.05rem; color: var(--ink-2); margin: 0; }
.move .name { font-size: clamp(2.6rem, 6.5vw, 4.4rem); font-weight: 700; letter-spacing: -0.035em; line-height: 1.04;
              margin: 0.25rem 0 0.6rem; color: var(--ink); }
.move .why { font-size: 1.2rem; line-height: 1.45; color: var(--ink); margin: 0; max-width: 44rem; }

.names-title { font-size: 1rem; font-weight: 600; color: var(--ink-2); margin: 0.4rem 0 0.45rem; }
.names { display: flex; flex-wrap: wrap; gap: 0.5rem; margin: 0 0 1rem; }
.names span { background: #fff; border: 1px solid var(--line); border-radius: 980px; padding: 0.4rem 0.95rem;
              font-size: 1rem; color: var(--ink); }

.likely { margin: 0.4rem 0 1.2rem; }
.likely .row { display: grid; grid-template-columns: minmax(8rem, 13rem) 1fr 3.5rem; align-items: center;
               gap: 1rem; padding: 0.55rem 0; border-bottom: 1px solid #e8e8ed; }
.likely .row:last-child { border-bottom: none; }
.likely .champ { font-size: 1.35rem; font-weight: 600; color: var(--ink); line-height: 1.2; }
.likely .meta { display: block; font-size: 0.9rem; font-weight: 400; color: var(--ink-2); }
.likely .bar { height: 8px; border-radius: 980px; background: #e8e8ed; overflow: hidden; }
.likely .bar i { display: block; height: 100%; border-radius: 980px; background: var(--accent); }
.likely .pct { font-size: 1.05rem; color: var(--ink-2); text-align: right; font-variant-numeric: tabular-nums; }

.step { padding: 2.2rem 0 0.6rem; }
.step h3 { font-size: clamp(1.5rem, 3vw, 2rem); font-weight: 700; letter-spacing: -0.025em; line-height: 1.12;
           margin: 0; padding: 0; color: var(--ink); }
.step p { font-size: 1.05rem; color: var(--ink-2); margin: 0.4rem 0 0; line-height: 1.45; }

.result { border-radius: 20px; padding: 1.3rem 1.6rem; margin: 0.5rem 0 1rem; background: #eef5ff; }
.result p { margin: 0; font-size: 1.2rem; line-height: 1.4; color: var(--ink); }
.result .hit { color: #0a7d32; font-weight: 600; }

.board { display: grid; grid-template-columns: 1fr 1fr; gap: 2rem; margin: 0.5rem 0 0.5rem; }
.board .team { font-size: 1.15rem; font-weight: 600; color: var(--ink); margin-bottom: 0.15rem; }
.board .team i { display: inline-block; width: 0.7rem; height: 0.7rem; border-radius: 50%; margin-right: 0.5rem; }
.board .sub { font-size: 0.92rem; color: var(--ink-2); margin-bottom: 0.7rem; }
.board .cols { display: grid; grid-template-columns: 1fr 1fr; gap: 0.6rem; }
.board .head { font-size: 0.85rem; color: var(--ink-3); margin-bottom: 0.3rem; }
.board .slot { border: 1px solid #e3e3e8; border-radius: 12px; padding: 0.45rem 0.7rem; margin-bottom: 0.4rem;
               min-height: 2.35rem; display: flex; align-items: baseline; gap: 0.5rem; background: #fff; }
.board .slot small { font-size: 0.75rem; color: var(--ink-3); min-width: 2.6rem; }
.board .slot b { font-size: 1rem; font-weight: 600; color: var(--ink); }
.board .slot.ban b { font-weight: 500; color: var(--ink-2); }
.board .slot.next { border: 2px solid var(--accent); background: #f0f6ff; }
@media (max-width: 640px) { .board { grid-template-columns: 1fr; } }

/* The mode and draft-source switches as segmented controls (Streamlit 1.65 and 1.68 markup) */
.st-key-mode [role="radiogroup"], .st-key-draft_source [role="radiogroup"] {
  display: inline-flex; flex-wrap: nowrap; gap: 0; background: #e8e8ed; border-radius: 980px; padding: 3px; }
.st-key-mode [role="radiogroup"] > div, .st-key-draft_source [role="radiogroup"] > div { margin: 0; }
.st-key-mode label[data-testid="stRadioOption"], .st-key-draft_source label[data-testid="stRadioOption"],
.st-key-mode label[data-baseweb="radio"], .st-key-draft_source label[data-baseweb="radio"] {
  margin: 0; padding: 0.42rem 1.05rem; border-radius: 980px; cursor: pointer; transition: background 0.15s; }
.st-key-mode label[data-testid="stRadioOption"] > div > div:first-child,
.st-key-draft_source label[data-testid="stRadioOption"] > div > div:first-child,
.st-key-mode label[data-baseweb="radio"] > div:first-child,
.st-key-draft_source label[data-baseweb="radio"] > div:first-child { display: none; }
.st-key-mode label[data-selected="true"], .st-key-draft_source label[data-selected="true"],
.st-key-mode label:has(input:checked), .st-key-draft_source label:has(input:checked) {
  background: #fff; box-shadow: 0 1px 4px rgba(0, 0, 0, 0.14); }
.st-key-mode label p, .st-key-draft_source label p { font-weight: 500; white-space: nowrap; }
.st-key-mode label:has(input:focus-visible), .st-key-draft_source label:has(input:focus-visible) {
  outline: 2px solid var(--accent); outline-offset: 1px; }
.st-key-mode { display: flex; justify-content: flex-end; }

.st-key-support_rules { background: var(--tile); border-radius: 20px; padding: 1.4rem 1.7rem 0.9rem; margin: 0.6rem 0 0.4rem; }
.st-key-support_rules p, .st-key-support_rules li { font-size: 1.02rem; line-height: 1.5; }

[data-testid="stExpander"] details { border: none; background: var(--tile); border-radius: 16px; }
[data-testid="stExpander"] summary { font-weight: 500; }
[data-baseweb="tab-list"] { gap: 0.4rem; }
</style>
"""


def inject_css():
    st.markdown(CSS, unsafe_allow_html=True)


def html(text):
    """Escape text, then turn **bold** into <b>bold</b> (the app's sentences use Markdown bold)."""
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escape(str(text)))


def show(markup):
    st.markdown(markup, unsafe_allow_html=True)


def brand(name):
    show(f'<div class="brand">{escape(name)}</div>')


def hero(title, subtitle=None):
    sub = f"<p>{subtitle}</p>" if subtitle else ""
    show(f'<div class="hero"><h1>{escape(title)}</h1>{sub}</div>')


def section(title, lead=None):
    sub = f"<p>{lead}</p>" if lead else ""
    show(f'<div class="section"><h2>{escape(title)}</h2>{sub}</div>')


def heading(title, lead=None):
    """A smaller section title, for steps inside a section."""
    sub = f"<p>{lead}</p>" if lead else ""
    show(f'<div class="step"><h3>{escape(title)}</h3>{sub}</div>')


def tiles(items, columns=2):
    """items: (heading, body markup), in a grid of `columns` equal-height tiles."""
    cells = "".join(f'<div class="tile"><h3>{escape(heading)}</h3><p>{body}</p></div>' for heading, body in items)
    show(f'<div class="tiles" style="--cols:{columns}">{cells}</div>')


def move(label, name, why):
    show(f'<div class="move"><p class="label">{escape(label)}</p><div class="name">{escape(name)}</div>'
         f'<p class="why">{why}</p></div>')


def names(title, values):
    values = [v for v in values if v]
    if not values:
        return
    chips = "".join(f"<span>{escape(str(v))}</span>" for v in values)
    show(f'<div class="names-title">{escape(title)}</div><div class="names">{chips}</div>')


def likely(rows):
    """rows: (champion, detail, share 0-1). A ranked list with bars."""
    top = max((share for _, _, share in rows), default=0) or 1
    body = "".join(
        f'<div class="row"><div class="champ">{escape(champ)}<span class="meta">{escape(detail)}</span></div>'
        f'<div class="bar"><i style="width:{share / top * 100:.0f}%"></i></div>'
        f'<div class="pct">{share * 100:.0f}%</div></div>'
        for champ, detail, share in rows)
    show(f'<div class="likely">{body}</div>')


def result(markup):
    show(f'<div class="result"><p>{markup}</p></div>')
