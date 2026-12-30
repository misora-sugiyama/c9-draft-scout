"""
One-click pre-match report: a single self-contained HTML page (prints cleanly to PDF) that
puts a team's draft, objective, jungle and support tendencies on one sheet for the coach.

app.py gathers the numbers; this module only turns them into HTML.
"""
import html
import re

import pandas as pd

from macro import camp_label, mmss
from rift import CAMPS, LANE_LINES, PITS

SIZE = 15000
PATH_COLORS = {"top": "#0f9d8a", "bot": "#e8771e"}

CSS = """
html{background:#fff;color-scheme:light}
body{font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#1c1f24;max-width:960px;
     margin:24px auto;padding:0 20px;line-height:1.45;font-size:14px}
h1{font-size:26px;margin:0 0 4px} h2{font-size:18px;margin:28px 0 8px;border-bottom:2px solid #1c1f24;
   padding-bottom:4px} h3{font-size:15px;margin:16px 0 6px}
.sub{color:#5b6470;margin:0 0 16px} .muted{color:#5b6470;font-size:12px}
.take{background:#f3f6fa;border-left:4px solid #1f6feb;padding:10px 16px;margin:12px 0}
.take li{margin:4px 0}
table.t{border-collapse:collapse;width:100%;margin:6px 0 10px;font-size:13px}
table.t th{text-align:left;background:#f0f2f5;padding:5px 8px;border-bottom:1px solid #d0d5dc}
table.t td{padding:4px 8px;border-bottom:1px solid #eceff3}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:18px}
.kpis{display:flex;gap:12px;flex-wrap:wrap;margin:8px 0}
.kpi{border:1px solid #d0d5dc;border-radius:6px;padding:8px 12px;min-width:120px}
.kpi b{display:block;font-size:20px} .kpi span{color:#5b6470;font-size:12px}
.maps{display:flex;gap:24px;flex-wrap:wrap} .maps figure{margin:0;width:300px} figcaption{font-size:12px;color:#5b6470}
footer{margin-top:32px;color:#5b6470;font-size:11px;border-top:1px solid #d0d5dc;padding-top:8px}
@media print{body{margin:0;max-width:none} h2{break-after:avoid} .grid,.maps,table{break-inside:avoid}}
"""


def esc(text):
    return html.escape(str(text))


def md(text):
    """The app's '**bold**' sentences -> HTML."""
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc(text))


def table(df):
    if df is None or len(df) == 0:
        return '<p class="muted">No data in the current filter.</p>'
    return df.to_html(index=False, border=0, classes="t", na_rep="–",
                      float_format=lambda v: f"{v:.0f}" if float(v).is_integer() else f"{v:.1f}")


def kpis(items):
    return '<div class="kpis">' + "".join(
        f'<div class="kpi"><b>{esc(v)}</b><span>{esc(k)}</span></div>' for k, v in items) + "</div>"


def pct(v):
    return "–" if v is None or pd.isna(v) else f"{v * 100:.0f}%"


# ---------------------------------------------------------------- map

def svg_map(paths, size=300):
    """Lanes, river, camps and one line per game from 1:30 to 3:15, the first clear (colour = half they started on)."""
    s = size / SIZE

    def pt(x, y):
        return f"{x * s:.1f},{(SIZE - y) * s:.1f}"

    out = [f'<svg viewBox="0 0 {size} {size}" width="{size}" height="{size}" '
           f'xmlns="http://www.w3.org/2000/svg" role="img">',
           f'<rect width="{size}" height="{size}" fill="#e9eee8" rx="6"/>',
           f'<polygon points="{pt(0, 0)} {pt(4200, 0)} {pt(4200, 4200)} {pt(0, 4200)}" fill="#cfe0f7"/>',
           f'<polygon points="{pt(10700, 10700)} {pt(SIZE, 10700)} {pt(SIZE, SIZE)} {pt(10700, SIZE)}" fill="#f6d2d2"/>',
           f'<polyline points="{pt(2300, 12700)} {pt(12700, 2300)}" stroke="#9cc3e6" stroke-width="{900 * s:.1f}" '
           f'fill="none" stroke-linecap="round" opacity="0.8"/>']
    for pts in LANE_LINES.values():
        out.append(f'<polyline points="{" ".join(pt(x, y) for x, y in pts)}" stroke="#c9cfc6" '
                   f'stroke-width="{900 * s:.1f}" fill="none" stroke-linejoin="round"/>')
    for side, camps in CAMPS.items():
        color = "#2a62c9" if side == "blue" else "#c93a3a"
        for x, y in camps.values():
            out.append(f'<circle cx="{x * s:.1f}" cy="{(SIZE - y) * s:.1f}" r="{size / 90:.1f}" fill="{color}" opacity="0.7"/>')
    for x, y in PITS.values():
        out.append(f'<circle cx="{x * s:.1f}" cy="{(SIZE - y) * s:.1f}" r="{size / 45:.1f}" fill="none" stroke="#6b6f76" stroke-width="1.5"/>')
    if paths is not None and len(paths):
        for _, g in paths.sort_values("t").groupby(["series_id", "game"]):
            color = PATH_COLORS.get(g["start_half"].iloc[0], "#888")
            out.append(f'<polyline points="{" ".join(pt(x, y) for x, y in zip(g["x"], g["y"]))}" '
                       f'stroke="{color}" stroke-width="1.6" fill="none" opacity="0.55"/>')
            x, y = g["x"].iloc[0], g["y"].iloc[0]
            out.append(f'<circle cx="{x * s:.1f}" cy="{(SIZE - y) * s:.1f}" r="3.2" fill="white" stroke="{color}" stroke-width="1.5"/>')
    out.append("</svg>")
    return "".join(out)


# ---------------------------------------------------------------- report

def takeaway_items(c):
    """Auto-written key points from the numbers in the report context `c`, as (heading, markup)."""
    items = []
    if c.get("tendency"):
        items.append(("In the draft", md(re.sub(r"^Biggest tendency: ", "", c["tendency"]))))
    if c.get("bans") is not None and len(c["bans"]):
        top = c["bans"].head(3)
        items.append(("Ban targets", ", ".join(
            f"<b>{esc(r.Champion)}</b> ({esc(r.Player)}, {r.Games} games)" for r in top.itertuples())
            + " are comfort picks they can still play."))
    if c.get("objective_sentence"):
        items.append(("Objectives", md(re.sub(r"^Biggest objective tendency: ", "", c["objective_sentence"]))))
    j = c.get("jungle")
    if j:
        parts = []
        for side in ("blue", "red"):
            pred = j["pred"].get(side)
            if pred:
                half = "top" if pred["start_top"] >= 0.5 else "bot"
                p = pred["start_top"] if half == "top" else 1 - pred["start_top"]
                parts.append(f"on {side} side starts on the <b>{camp_label(side, half).lower()}</b> "
                             f"({p * 100:.0f}%)")
        prof = j["profile"]
        gank = ""
        if prof is not None and not pd.isna(prof["gank_secs"]):
            lanes = prof["gank_lanes"].drop("none")
            gank = (f", and the first gank usually goes <b>{lanes.idxmax()}</b> at around <b>{mmss(prof['gank_secs'])}</b>")
        if parts:
            items.append(("Their jungler", f"<b>{esc(j['name'])}</b> " + " and ".join(parts) + gank + "."))
    s = c.get("support")
    if s:
        stats, league, ranks = s["profile"]
        items.append(("Their support", f"<b>{esc(s['name'])}</b> first roams at a median of <b>{mmss(stats['first'])}</b> "
                                       f"(league {mmss(league['first'])}), with {stats['roams']:.1f} roams and "
                                       f"{stats['kills']:.1f} roam kills per game before 14:00."))
    lanes = c.get("lanes")
    if lanes and not pd.isna(lanes.get("swap")):
        items.append(("Lane swaps", f"They swap lanes in {pct(lanes['swap'])} of games "
                                    f"(league {pct(lanes['league_swap'])})."))
    return items


def takeaways(c):
    """The key points as plain markup lines, for the printed report."""
    return [f"{heading}: {body}" for heading, body in takeaway_items(c)]


def prematch_report(c):
    """c: dict built by app.report_context(). Returns the full HTML page."""
    body = [f"<h1>Pre-match report: {esc(c['team'])}</h1>",
            f'<p class="sub">{esc(c["subtitle"])}</p>',
            kpis([("Games", c["games"]), ("Win rate", pct(c["win_rate"])),
                  ("Blue / Red", c["sides"]), ("Latest patch", c["patch"])])]
    items = takeaways(c)
    if items:
        body.append('<div class="take"><b>Key takeaways</b><ul>' + "".join(f"<li>{i}</li>" for i in items) + "</ul></div>")

    body.append("<h2>Draft</h2><h3>When they lock each role</h3>" + table(c["timing"]))
    body.append("<h3>Ban suggestions</h3>" + table(c["bans"]))
    body.append("<h3>Champion pools (current roster, top 5 by games)</h3><div class='grid'>")
    for role, player, pool in c["pools"]:
        body.append(f"<div><b>{esc(role)} · {esc(player)}</b>{table(pool)}</div>")
    body.append("</div>")

    body.append("<h2>Objectives</h2>")
    summ = c.get("objective_summary")
    if summ:
        body.append(kpis([("Opening objective: dragon", pct(summ["opening_dragon"])),
                          ("Opening objective: grubs", pct(summ["opening_grub"])),
                          ("Void grubs per game", f"{summ['grubs']:.1f} (lg {summ['league_grubs']:.1f})"),
                          ("Dragons per game", f"{summ['dragons']:.1f} (lg {summ['league_dragons']:.1f})")]))
    body.append(table(c.get("objectives")))
    body.append('<p class="muted">Expected % = how often teams on the same sides get it. '
                'Red side takes first dragon far more often than blue side, so the side split matters.</p>')

    j = c.get("jungle")
    if j:
        body.append(f"<h2>Jungle: {esc(j['name'])}</h2>")
        rows = []
        for side in ("blue", "red"):
            p, pred = j["sides"].get(side), j["pred"].get(side)
            if not p:
                continue
            rows.append({"Side": side.title(), "Games": p["games"],
                         "Starts top half": pct(p["start_top"]),
                         "Predicted top-half start": pct(pred["start_top"]) if pred else "–",
                         "Most common camp": f"{p['camps'].index[0]} ({pct(p['camps'].iloc[0])})",
                         "Full clear": pct(p["full_clear"]),
                         "First gank (median)": mmss(p["gank_secs"]),
                         "Gank lane top / mid / bot": " / ".join(pct(p["gank_lanes"][l]) for l in ("top", "mid", "bot"))})
        body.append(table(pd.DataFrame(rows)))
        body.append('<div class="maps">')
        for side in ("blue", "red"):
            paths = j["paths"].get(side)
            if paths is not None and len(paths):
                body.append(f"<figure>{svg_map(paths)}<figcaption>{side.title()} side, last "
                            f"{paths[['series_id', 'game']].drop_duplicates().shape[0]} games, first clear (1:30 to 3:15). "
                            "Green = started on the top half, orange = bottom half; circles mark 1:30.</figcaption></figure>")
        body.append("</div>")

    s = c.get("support")
    if s:
        stats, league, ranks = s["profile"]
        body.append(f"<h2>Support roams: {esc(s['name'])}</h2>")
        body.append(table(pd.DataFrame([
            {"": "This support", "Roams / game": f"{stats['roams']:.1f}", "First roam (median)": mmss(stats["first"]),
             "Roams before 8:00": f"{stats['lane']:.1f}", "Roam kills / game": f"{stats['kills']:.2f}",
             "Roam deaths / game": f"{stats['deaths']:.2f}", "With jungler": pct(stats["with_jungler"])},
            {"": "League", "Roams / game": f"{league['roams']:.1f}", "First roam (median)": mmss(league["first"]),
             "Roams before 8:00": f"{league['lane']:.1f}", "Roam kills / game": f"{league['kills']:.2f}",
             "Roam deaths / game": f"{league['deaths']:.2f}", "With jungler": "–"}])))
        body.append('<p class="muted">Roam = the support leaves the bot side of the map (not to base) and '
                    'reaches at least the mid lane, between 3:00 and 14:00. Games with a lane swap are left out.</p>')

    body.append("<h2>Recent games</h2>" + table(c["recent"]))
    body.append(f"<footer>{esc(c['footer'])}</footer>")
    return (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>Pre-match report: "
            f"{esc(c['team'])}</title><style>{CSS}</style></head><body>{''.join(body)}</body></html>")
