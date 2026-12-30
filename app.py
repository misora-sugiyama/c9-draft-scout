"""
C9 Draft Scout: pre-match draft and macro scouting for League of Legends coaches.

Two modes. Pre-match prep: Team scouting (draft timing, lane setup, champion pools), Macro
(objective priority, support roams), Jungle (start camp, first gank, route prediction and map),
Fearless history, Meta by patch, and Report (the one-click pre-match report, also in the sidebar).
Draft room: pick-by-pick advice for a live draft or a replay of a past one, early-game alerts,
and what each player has left in a Fearless series.

Run:   streamlit run app.py   (or the "Streamlit app" run configuration in PyCharm)
Data:  ~/c9-data/processed/ built by build_drafts.py, build_laneswaps.py, build_champions.py,
       build_macro.py and build_predictor.py (derived from GRID data, never commit).
       Set the C9_DATA environment variable to use another folder. If the tables are missing,
       setup_data.py loads the GRID starter data and builds them on the first start.
"""
import json
import os
from html import escape as html_escape
from datetime import timedelta
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

import draft
import macro
import setup_data
import ui
import predict
from report import prematch_report, takeaway_items
from rift import CAMPS, LANE_LINES

DATA_DIR = Path(os.environ.get("C9_DATA", Path.home() / "c9-data" / "processed"))
DRAFTS = DATA_DIR / "drafts.csv"
LANES = DATA_DIR / "laneswaps.csv"
CHAMPIONS = DATA_DIR / "champions.csv"
PICK_BACKTEST = DATA_DIR / "pick_backtest.json"

ROLES = ["top", "jungle", "mid", "bot", "support"]
ROLE_LABEL = {"top": "Top", "jungle": "Jungle", "mid": "Mid", "bot": "Bot", "support": "Support"}
PERIODS = {"All data": None, "Last 6 months": 182, "Last 3 months": 91}
MIN_GAMES = 10        # below this, a team's percentages are flagged as a small sample
MIN_PATCH_GAMES = 10  # patches with fewer games are left out of the meta views
KEYS = ["series_id", "game", "team_id"]


# ---------------------------------------------------------------- helpers

def patch_label(patch):
    """'15.6' -> '15.06', so patches sort correctly as text (15.06 comes before 15.10)."""
    try:
        major, minor = str(patch).split(".")[:2]
        return f"{int(major)}.{int(minor):02d}"
    except ValueError:
        return ""


def pct(value):
    return "–" if pd.isna(value) else f"{value * 100:.0f}%"


# ---------------------------------------------------------------- data

def file_stamp(*paths):
    """Modification times. The cached loaders take them as an argument, so a table rebuilt while
    the app is running is read again instead of served from the cache."""
    return tuple(Path(p).stat().st_mtime if Path(p).exists() else 0 for p in paths)


MACRO_FILES = ("objectives.csv", "jungle.csv", "jungle_paths.csv", "roams.csv", "lane_gold.csv")


@st.cache_data
def load_drafts(path, stamp=None):
    df = pd.read_csv(path, dtype={"series_id": str, "game": str, "team_id": str,
                                  "opponent_id": str, "player_id": str, "patch": str})
    df["won"] = df["won"].astype(str).str.lower().eq("true")
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df["team_pick_no"] = pd.to_numeric(df["team_pick_no"], errors="coerce")
    df["patch_label"] = df["patch"].map(patch_label)
    return df


@st.cache_data
def load_lanes(path, stamp=None):
    if not Path(path).exists():
        return None
    return pd.read_csv(path, dtype={"series_id": str, "game": str, "team_id": str})


@st.cache_data
def load_champions(path, stamp=None):
    if not Path(path).exists():
        return None
    champs = pd.read_csv(path)
    champs["ranged"] = champs["ranged"].astype(str).str.lower().eq("true")
    return champs


@st.cache_data
def load_macro(folder, stamp=None):
    """objectives, jungle, jungle_paths, roams, lane_gold (each None if build_macro.py has not run)."""
    f = Path(folder)
    return (macro.read(f / "objectives.csv", detail=str, assists=str), macro.read(f / "jungle.csv"),
            macro.read(f / "jungle_paths.csv"), macro.read(f / "roams.csv"), macro.read(f / "lane_gold.csv"))


@st.cache_data
def load_backtest(path, stamp=None):
    return json.loads(Path(path).read_text()) if Path(path).exists() else None


@st.cache_resource(show_spinner="Building the pick model…")
def _pick_model(df, code_version):
    return predict.build_model(df)


def pick_model(df):
    """The cached model is rebuilt whenever predict.py or draft.py changes (a model object
    made by older code would lack newer methods)."""
    version = max(os.path.getmtime(predict.__file__), os.path.getmtime(draft.__file__))
    return _pick_model(df, version)


def filter_data(df, leagues, days):
    out = df[df["league"].isin(leagues)]
    if days:
        out = out[out["date"] >= df["date"].max() - timedelta(days=days)]
    return out


def build_team_games(df, lanes, champs):
    """One row per team per game: result, side, patch, lane setup, and whether the top laner was ranged."""
    tg = df.drop_duplicates(KEYS)[KEYS + ["team", "side", "opponent", "won", "date",
                                          "patch_label", "league"]]
    if lanes is not None:
        tg = tg.merge(lanes[KEYS + ["lane_setup"]], on=KEYS, how="left")
    else:
        tg["lane_setup"] = None
    labelled = tg["lane_setup"].isin(["swap", "standard", "other"])
    tg["swap"] = (tg["lane_setup"] == "swap").astype(float).where(labelled)

    if champs is not None:
        ranged = dict(zip(champs["champion"], champs["ranged"]))
        tops = df[(df["action"] == "pick") & (df["role"] == "top")].drop_duplicates(KEYS)
        tops = tops.assign(ranged_top=tops["champion"].map(ranged).astype(float))
        tg = tg.merge(tops[KEYS + ["ranged_top"]], on=KEYS, how="left")
    else:
        tg["ranged_top"] = float("nan")
    return tg


def team_directory(df):
    """team_id -> latest team name and number of games in the current filter."""
    games = df.drop_duplicates(KEYS)
    names = games.sort_values("date").groupby("team_id")["team"].last()
    counts = games.groupby("team_id").size()
    return pd.DataFrame({"name": names, "games": counts}).sort_values("games", ascending=False)


# ---------------------------------------------------------------- team scouting

def pick_timing(picks, team_id):
    """Per role: share of games where the team locks that role in phase 1, vs the whole filter."""
    picks = picks[picks["role"].isin(ROLES)]

    def summarize(p):
        g = p.groupby("role")["team_pick_no"]
        return pd.DataFrame({
            "games": g.size(),
            "phase1_pct": g.apply(lambda s: (s <= 3).mean() * 100),
            "avg_pick": g.mean(),
        }).reindex(ROLES)

    team = summarize(picks[picks["team_id"] == team_id])
    league = summarize(picks)
    return pd.DataFrame({
        "Role": [ROLE_LABEL[r] for r in ROLES],
        "Games": team["games"].fillna(0).astype(int).values,
        "Phase 1 %": team["phase1_pct"].round(0).values,
        "League avg %": league["phase1_pct"].round(0).values,
        "Diff (pts)": (team["phase1_pct"] - league["phase1_pct"]).round(0).values,
        "Avg pick #": team["avg_pick"].round(1).values,
        "League avg pick #": league["avg_pick"].round(1).values,
    })


def biggest_tendency(timing, team_name):
    """One sentence about the role whose timing differs most from the league."""
    t = timing[timing["Games"] >= MIN_GAMES].dropna(subset=["Diff (pts)"])
    if t.empty:
        return None
    row = t.loc[t["Diff (pts)"].abs().idxmax()]
    direction = "more" if row["Diff (pts)"] > 0 else "less"
    return (f"Biggest tendency: **{team_name}** locks in **{row['Role']}** during phase 1 "
            f"in **{row['Phase 1 %']:.0f}%** of games, {abs(row['Diff (pts)']):.0f} pts "
            f"{direction} often than the league ({row['League avg %']:.0f}%).")


def pick_order_distribution(picks, team_id, role):
    """Share of games in which `role` was the team's 1st, 2nd ... 5th pick."""
    p = picks[picks["role"] == role]

    def dist(x):
        order = x["team_pick_no"].dropna().astype(int)
        return order.value_counts(normalize=True).reindex([1, 2, 3, 4, 5], fill_value=0) * 100

    out = pd.DataFrame({"This team": dist(p[p["team_id"] == team_id]),
                        "League avg": dist(p)})
    out.index = [f"Pick {i}" for i in out.index]
    return out.round(1)


def champion_pools(picks, team_id):
    """Per player: games, number of champions; per champion: games, win %, last played."""
    p = picks[(picks["team_id"] == team_id) & picks["role"].isin(ROLES)]
    champs = (p.groupby(["role", "player", "champion"])
              .agg(games=("won", "size"), wins=("won", "sum"), last_played=("date", "max"))
              .reset_index())
    champs["win_pct"] = (champs["wins"] / champs["games"] * 100).round(0)
    players = (p.groupby(["role", "player"])
               .agg(games=("won", "size"), champions=("champion", "nunique"),
                    last_played=("date", "max"))
               .reset_index()
               .sort_values("last_played", ascending=False))
    return players, champs


# ---------------------------------------------------------------- meta by patch

def meta_by_patch(tg):
    """Per patch: games, share of teams that lane swap, share of teams with a ranged top laner."""
    t = tg[tg["patch_label"] != ""]
    games = t.drop_duplicates(["series_id", "game"]).groupby("patch_label").size()
    g = t.groupby("patch_label")
    out = pd.DataFrame({
        "Games": games,
        "Lane swap %": g["swap"].mean() * 100,
        "Ranged top %": g["ranged_top"].mean() * 100,
    }).sort_index()
    return out[out["Games"] >= MIN_PATCH_GAMES].round(1)


def champion_meta(df, patch, role):
    """Picks, bans, presence and win rate per champion on one patch (optionally one role)."""
    p = df[df["patch_label"] == patch]
    n_games = p.drop_duplicates(["series_id", "game"]).shape[0]
    picks = p[(p["action"] == "pick") & p["role"].isin(ROLES)]
    if role != "all":
        picks = picks[picks["role"] == role]
    stats = picks.groupby("champion").agg(
        Picks=("won", "size"), Wins=("won", "sum"),
        Role=("role", lambda s: ROLE_LABEL.get(s.value_counts().idxmax(), "")))
    bans = p[p["action"] == "ban"].groupby("champion").size().rename("Bans")
    table = stats.join(bans, how="left" if role != "all" else "outer")
    table[["Picks", "Wins", "Bans"]] = table[["Picks", "Wins", "Bans"]].fillna(0)
    table["Role"] = table["Role"].fillna("")
    table["Presence %"] = (table["Picks"] + table["Bans"]) / max(n_games, 1) * 100
    table["Win %"] = (table["Wins"] / table["Picks"] * 100).where(table["Picks"] > 0)
    return table.sort_values("Presence %", ascending=False)


# ---------------------------------------------------------------- fearless series

def current_roster(picks, team_id):
    """role -> (player_id, player name), taken from the team's most recent game."""
    t = picks[(picks["team_id"] == team_id) & picks["role"].isin(ROLES)]
    if t.empty:
        return {}
    last = t.sort_values(["date", "series_id", "game"]).iloc[-1]
    game = t[(t["series_id"] == last["series_id"]) & (t["game"] == last["game"])]
    return {r.role: (r.player_id, r.player) for r in game.itertuples()}


def comfort_pool(picks, player_id, locked):
    """Every champion a player has played in the filter, marked Available or Locked."""
    p = picks[picks["player_id"] == player_id]
    pool = p.groupby("champion").agg(games=("won", "size"), wins=("won", "sum"),
                                     last_played=("date", "max"))
    pool["win_pct"] = pool["wins"] / pool["games"] * 100
    pool["locked"] = pool.index.isin(locked)
    return pool.sort_values(["games", "win_pct"], ascending=False)


def ban_suggestions(picks, roster, locked, top=5):
    """Opponent comfort picks that are still available: score = games x (0.5 + win rate)."""
    rows = []
    for role in ROLES:
        if role not in roster:
            continue
        player_id, name = roster[role]
        pool = comfort_pool(picks, player_id, locked)
        pool = pool[~pool["locked"] & (pool["games"] >= 3)]
        for champ, r in pool.iterrows():
            rows.append({"Champion": champ, "Player": name, "Role": ROLE_LABEL[role],
                         "Games": int(r["games"]), "Win %": round(r["win_pct"]),
                         "Score": r["games"] * (0.5 + r["win_pct"] / 100)})
    if not rows:
        return pd.DataFrame()
    out = pd.DataFrame(rows).sort_values("Score", ascending=False).head(top)
    out["Score"] = out["Score"].round(1)
    return out


def comfort_by_game(picks):
    """Share of picks that are one of the player's 5 most-played champions, by game number."""
    p = picks[picks["player_id"].notna() & picks["role"].isin(ROLES)].copy()
    counts = p.groupby(["player_id", "champion"]).size().rename("n").reset_index()
    counts["rank"] = counts.groupby("player_id")["n"].rank(method="first", ascending=False)
    top5 = set(zip(counts.loc[counts["rank"] <= 5, "player_id"], counts.loc[counts["rank"] <= 5, "champion"]))
    p["top5"] = [(pid, c) in top5 for pid, c in zip(p["player_id"], p["champion"])]
    p["game_no"] = pd.to_numeric(p["game"], errors="coerce")
    return p, top5


def series_list(tg, team_id):
    """The team's series in the filter, newest first, with score line."""
    t = tg[tg["team_id"] == team_id]
    s = t.groupby("series_id").agg(date=("date", "min"), opponent=("opponent", "first"),
                                   games=("game", "nunique"), wins=("won", "sum"))
    s["label"] = [f"{d:%Y-%m-%d} vs {o}  ({int(w)}-{int(g - w)})"
                  for d, o, g, w in zip(s["date"], s["opponent"], s["games"], s["wins"])]
    return s.sort_values("date", ascending=False)


# ---------------------------------------------------------------- jungle map

def map_chart(paths, title):
    """Summoner's Rift sketch with one line per game (the jungler's first clear, 1:30 to 3:15)."""
    scale = alt.Scale(domain=[0, 15000])
    x, y = alt.X("x:Q", scale=scale, axis=None), alt.Y("y:Q", scale=scale, axis=None)
    lanes = pd.DataFrame([{"lane": lane, "order": i, "x": px, "y": py}
                          for lane, pts in LANE_LINES.items() for i, (px, py) in enumerate(pts)])
    camps = pd.DataFrame([{"Camp": name, "Owner": owner.title(), "x": cx, "y": cy}
                          for owner, cs in CAMPS.items() for name, (cx, cy) in cs.items()])
    river = pd.DataFrame({"x": [2300, 12700], "y": [12700, 2300]})
    layers = [
        alt.Chart(river).mark_line(color="#9cc3e6", strokeWidth=16, opacity=0.7).encode(x=x, y=y),
        alt.Chart(lanes).mark_line(color="#c9cfc6", strokeWidth=14).encode(
            x=x, y=y, detail="lane:N", order="order:Q"),
        alt.Chart(camps).mark_circle(size=70, opacity=0.8).encode(
            x=x, y=y, color=alt.Color("Owner:N", scale=alt.Scale(domain=["Blue", "Red"], range=["#2a62c9", "#c93a3a"]),
                                      legend=None), tooltip=["Camp", "Owner"]),
    ]
    if paths is not None and len(paths):
        p = paths.assign(Game=paths["series_id"] + "-" + paths["game"],
                         Start=paths["start_half"].map({"top": "Top half", "bot": "Bottom half"}),
                         Time=paths["t"].map(macro.mmss), Date=paths["date"].dt.strftime("%Y-%m-%d"),
                         Champion=paths["champion"], Opponent=paths["opponent"])
        color = alt.Color("Start:N", title="Started on",
                          scale=alt.Scale(domain=["Top half", "Bottom half"], range=["#0f9d8a", "#e8771e"]))
        tip = ["Date", "Opponent", "Champion", "Time"]
        layers.append(alt.Chart(p).mark_line(opacity=0.5, strokeWidth=2).encode(
            x=x, y=y, detail="Game:N", order="t:Q", color=color, tooltip=tip))
        end_color = alt.Color("Start:N", legend=None,
                              scale=alt.Scale(domain=["Top half", "Bottom half"], range=["#0f9d8a", "#e8771e"]))
        layers.append(alt.Chart(p.sort_values("t").groupby("Game").tail(1)).mark_circle(size=40).encode(
            x=x, y=y, color=end_color, tooltip=tip))
    return (alt.layer(*layers).resolve_scale(color="independent").resolve_legend(color="independent")
            .properties(width=420, height=420, title=title)
            .configure_view(fill="#e9eee8", stroke=None))


FIRST_CLEAR_END = 195   # 3:15, when most junglers have finished their first clear


JUMP = 2500   # map units between two samples 3 s apart that no one can walk: a recall, death or teleport


def jungler_paths(jg, paths, player_id, side, last=20, until=FIRST_CLEAR_END):
    """Path points (1:30 to `until`) for a jungler's last `last` games on one side, with game details.
    Each game stops at the first recall, death or teleport, so no line jumps across the map."""
    games = jg[(jg["player_id"] == player_id) & (jg["side"] == side)].tail(last)
    cols = KEYS + ["start_half", "date", "champion", "opponent"]
    p = paths[paths["t"] <= until].merge(games[cols], on=KEYS).sort_values(KEYS + ["t"])
    by_game = [p[k] for k in KEYS]
    step = (p.groupby(KEYS)["x"].diff() ** 2 + p.groupby(KEYS)["y"].diff() ** 2) ** 0.5
    base = ((p["x"] < 4200) & (p["y"] < 4200)) | ((p["x"] > 10700) & (p["y"] > 10700))
    broken = step.notna() & ((step > JUMP) | base)
    return p[broken.astype(int).groupby(by_game).cummax().eq(0)]


# ---------------------------------------------------------------- pre-match report

def report_context(team_id, teams, tg, picks, macro_data, filter_text):
    """Every number the one-click report needs, for one team."""
    objectives, jungle, paths, roams = macro_data[:4]
    name = teams.at[team_id, "name"]
    games = tg[tg["team_id"] == team_id]
    roster = current_roster(picks, team_id)
    pools = []
    for role in ROLES:
        if role in roster:
            pid, player = roster[role]
            pool = comfort_pool(picks, pid, []).head(5)
            pools.append((ROLE_LABEL[role], player, pd.DataFrame({
                "Champion": pool.index, "Games": pool["games"].astype(int).values,
                "Win %": pool["win_pct"].round(0).values})))
    recent = games.sort_values("date", ascending=False).head(10)
    c = {
        "team": name,
        "subtitle": f"{filter_text} · last game {games['date'].max():%Y-%m-%d} · "
                    f"generated {pd.Timestamp.today():%Y-%m-%d} with C9 Draft Scout",
        "games": len(games), "win_rate": games["won"].mean(),
        "sides": f"{(games['side'] == 'blue').sum()} / {(games['side'] == 'red').sum()}",
        "patch": games.sort_values("date")["patch_label"].iloc[-1],
        "timing": pick_timing(picks, team_id),
        "bans": ban_suggestions(picks, roster, []),
        "pools": pools,
        "lanes": {"swap": games["swap"].mean(), "league_swap": tg["swap"].mean()},
        "recent": pd.DataFrame({"Date": recent["date"].dt.strftime("%Y-%m-%d"), "Patch": recent["patch_label"],
                                "Opponent": recent["opponent"], "Side": recent["side"],
                                "Lane setup": recent["lane_setup"],
                                "Result": recent["won"].map({True: "Win", False: "Loss"})}),
        "footer": "Data: official GRID esports data (Cloud9 x JetBrains hackathon). Roles are inferred, "
                  "positions are sampled every 3-4 s, so jungle and roam numbers are estimates. "
                  "C9 Draft Scout isn't endorsed by Riot Games and doesn't reflect the views or opinions "
                  "of Riot Games or anyone officially involved in producing or managing Riot Games "
                  "properties. Riot Games and all associated properties are trademarks or registered "
                  "trademarks of Riot Games, Inc.",
    }
    c["tendency"] = biggest_tendency(c["timing"], name)
    if objectives is not None:
        ot = macro.objective_table(objectives, tg)
        prof = macro.objective_profile(ot, team_id)
        c["objectives"] = prof
        c["objective_summary"] = macro.objective_summary(ot, team_id)
        c["objective_sentence"] = macro.objective_sentence(prof, name)
    if jungle is not None and "jungle" in roster:
        jg = macro.jungle_games(jungle, picks, tg)
        pid, player = roster["jungle"]
        sides = {s: macro.jungler_profile(jg, pid, s) for s in ("blue", "red")}
        c["jungle"] = {
            "name": player, "sides": sides,
            "pred": {s: macro.predict_route(jg, pid, s) for s in ("blue", "red") if sides[s]},
            "profile": macro.jungler_profile(jg[jg["player_id"] == pid].assign(side="any"), pid, "any"),
            "paths": {s: jungler_paths(jg, paths, pid, s, 15) for s in ("blue", "red")} if paths is not None else {},
        }
    if roams is not None and "support" in roster:
        rg = macro.roam_games(roams, tg)
        pid, player = roster["support"]
        profile = macro.support_profile(rg, pid)
        if profile:
            c["support"] = {"name": player, "profile": profile}
    return c


# ---------------------------------------------------------------- page

st.set_page_config(page_title="C9 Draft Scout", layout="wide", initial_sidebar_state="collapsed")
ui.inject_css()

if not setup_data.tables_ready():
    # A fresh clone or the hosted demo after a restart: the GRID data may not be bundled, so load it
    # from the official starter repository and build the tables (setup_data.py).
    with st.status("First start: loading the GRID data and building the tables. This takes about 2 minutes "
                   "and only happens when the app has just been started.", expanded=True) as setup_status:
        ready = setup_data.prepare(log=st.write)
        setup_status.update(label="Ready" if ready else "Setup failed", state="complete" if ready else "error")
    if not ready:
        st.error("Setup failed. Run `python setup_data.py` in a terminal to see the full error.")
        st.stop()
    st.rerun()

df_all = load_drafts(str(DRAFTS), file_stamp(DRAFTS))
lanes = load_lanes(str(LANES), file_stamp(LANES))
champs = load_champions(str(CHAMPIONS), file_stamp(CHAMPIONS))
leagues = sorted(df_all["league"].dropna().unique())

with st.sidebar:
    st.header("Data range")
    chosen = st.multiselect("Leagues", leagues, default=leagues)
    period = st.radio("Period", list(PERIODS))
    st.caption(f"Official GRID esports data, {df_all['date'].min():%B %Y} to {df_all['date'].max():%B %Y}. "
               "Pick, ban and jungle-start predictions are tested on later games.")
    if lanes is None or champs is None:
        st.info("Run build_laneswaps.py and build_champions.py to see lane swaps and ranged tops.")
df = filter_data(df_all, chosen, PERIODS[period])
if df.empty:
    st.warning("No games match the data range in the sidebar.")
    st.stop()
teams = team_directory(df)

PREP, DRAFT = "Pre-match prep", "Draft room"
nav_brand, nav_team, nav_mode = st.columns([1.1, 1.5, 1.7], vertical_alignment="center")
with nav_brand:
    ui.brand("C9 Draft Scout")
with nav_team:
    team_id = st.selectbox("Opponent", list(teams.index), key="opponent", label_visibility="collapsed",
                           format_func=lambda tid: f"Opponent: {teams.at[tid, 'name']}")

picks = df[df["action"] == "pick"]
tg = build_team_games(df, lanes, champs)

macro_data = load_macro(str(DATA_DIR), file_stamp(*(DATA_DIR / name for name in MACRO_FILES)))
objectives, jungle, jungle_paths, roams, lane_gold = macro_data
report_ctx = report_context(team_id, teams, tg, picks, macro_data, f"{', '.join(chosen)} · {period}")
report_html = prematch_report(report_ctx)
report_file = f"prematch-{str(teams.at[team_id, 'name']).lower().replace(' ', '-')}.html"

# Streamlit forgets a widget's value when the widget is not drawn, so switching to Pre-match prep
# in the middle of a draft would wipe the draft entered so far. Saving these keys again on every
# run keeps them while the other mode is shown.
KEEP_ACROSS_MODES = ("draft_source", "your_team", "our_side", "our_order", "game_no", "locked",
                     "replay_draft_series", "replay_game", "replay_step")
for _key in KEEP_ACROSS_MODES:
    if _key in st.session_state:
        st.session_state[_key] = st.session_state[_key]
with nav_mode:
    mode = st.radio("Mode", [PREP, DRAFT], key="mode", horizontal=True, label_visibility="collapsed")


def go_to_draft_room():
    st.session_state["mode"] = DRAFT


def show_overview(c):
    """Pre-match prep, first screen: the opponent in one page of plain sentences."""
    games = tg[tg["team_id"] == team_id]
    blue, red = (games["side"] == "blue").sum(), (games["side"] == "red").sum()
    ui.hero(c["team"], f"{len(games)} games in the data, last played on {games['date'].max():%-d %B %Y}. "
                       f"They won {games['won'].mean():.0%} of them, {blue} on blue side and {red} on red.")
    _, b1, b2, _ = st.columns([0.7, 1, 1, 0.7])
    with b1:
        st.download_button("Download the report", report_html, file_name=report_file, mime="text/html",
                           type="primary", key="report_download", width="stretch")
    with b2:
        st.button("Open the draft room", on_click=go_to_draft_room, key="open_draft_room", width="stretch")
    if len(games) < MIN_GAMES:
        st.warning(f"Only {len(games)} games in this data range, so treat the percentages as rough.")

    ui.section("What to know", f"The biggest habits of {c['team']}, each measured against the rest of the league.")
    ui.tiles(takeaway_items(c), columns=2)

    j = c.get("jungle")
    if j and any(p is not None and len(p) for p in j["paths"].values()):
        ui.section(f"How {j['name']} starts the game",
                   "Their jungler's first clear in the last 15 games on each side, from 1:30 to 3:15. "
                   "Green routes started on the top half of the map, orange ones on the bottom half.")
        cols = st.columns(2)
        for col, side in zip(cols, ("blue", "red")):
            paths = j["paths"].get(side)
            if paths is not None and len(paths):
                with col:
                    st.altair_chart(map_chart(paths, f"On {side} side"))


# ======================================================== tab 1: one team
def show_team_scouting():
    team_name = teams.at[team_id, "name"]
    games = tg[tg["team_id"] == team_id]

    st.caption(f"Last game {games['date'].max():%Y-%m-%d}, latest patch "
               f"{games.sort_values('date')['patch_label'].iloc[-1]}.")

    # --- draft timing
    st.subheader("When do they lock each role?")
    st.caption("Phase 1 = the team's 1st to 3rd pick, before the second ban phase. "
               "League avg = every team in the current filter.")
    timing = pick_timing(picks, team_id)
    sentence = biggest_tendency(timing, team_name)
    if sentence:
        st.markdown(sentence)
    st.dataframe(timing, hide_index=True)
    role = st.selectbox("Pick order for role", ROLES, index=ROLES.index("support"),
                        format_func=ROLE_LABEL.get)
    st.bar_chart(pick_order_distribution(picks, team_id, role), stack=False)

    # --- early lane setup
    st.subheader("Early lane setup")
    st.caption("Where their bot laner and support play between 1:30 and 4:00, from GRID position "
               "data. Swap = they start in the top lane instead of the bot lane.")
    league_swap = tg["swap"].mean()
    league_ranged = tg["ranged_top"].mean()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Lane swap rate", pct(games["swap"].mean()), f"league {pct(league_swap)}",
              delta_color="off")
    c2.metric("Swap on Blue side", pct(games.loc[games["side"] == "blue", "swap"].mean()))
    c3.metric("Swap on Red side", pct(games.loc[games["side"] == "red", "swap"].mean()))
    c4.metric("Ranged top laner", pct(games["ranged_top"].mean()), f"league {pct(league_ranged)}",
              delta_color="off")
    recent = games.sort_values("date", ascending=False).head(10)
    st.dataframe(pd.DataFrame({
        "Date": recent["date"].dt.date,
        "Patch": recent["patch_label"],
        "Opponent": recent["opponent"],
        "Side": recent["side"],
        "Lane setup": recent["lane_setup"],
        "Result": recent["won"].map({True: "Win", False: "Loss"}),
    }), hide_index=True)

    # --- champion pools
    st.subheader("Champion pools")
    st.caption("Every champion each player has played for this team in the current filter. "
               "In Fearless Draft, thin pools run dry in the later games of a series.")
    players, pool_champs = champion_pools(picks, team_id)
    pool_role = st.radio("Role", ROLES, key="pool_role", format_func=ROLE_LABEL.get, horizontal=True)
    role_players = players[players["role"] == pool_role]
    if role_players.empty:
        st.info("No games for this role in the current filter.")
    for _, pl in role_players.iterrows():
        st.markdown(f"**{pl['player']}** · {pl['games']} games · "
                    f"{pl['champions']} champions · last played {pl['last_played']:%Y-%m-%d}")
        pool = pool_champs[(pool_champs["role"] == pool_role) & (pool_champs["player"] == pl["player"])]
        pool = pool.sort_values(["games", "win_pct"], ascending=False)
        st.dataframe(pd.DataFrame({
            "Champion": pool["champion"],
            "Games": pool["games"],
            "Win %": pool["win_pct"],
            "Last played": pool["last_played"].dt.date,
        }), hide_index=True)

# ======================================================== tab 2: fearless series
def show_series_planner(your_id, locked, lineups=None, picks=picks):
    """Between games of a Fearless series: what each player has left, and ban targets.
    lineups: team_id -> {role: (player_id, name)} for the game on the board (default: latest roster).
    picks: the picks it may count (earlier games only in a replay)."""
    lineups = lineups or {}
    team_name = teams.at[team_id, "name"]
    opp_roster = lineups.get(team_id) or current_roster(picks, team_id)
    st.markdown(f"**Ban suggestions vs {team_name}** (their comfort picks that are still available)")
    bans = ban_suggestions(picks, opp_roster, locked)
    if bans.empty:
        st.info("No player has a champion with 3+ games left in the current filter.")
    else:
        st.dataframe(bans, hide_index=True)
    st.caption("Score = games played x (0.5 + win rate), from the current filter.")

    for label, tid in ((team_name, team_id), (teams.at[your_id, "name"], your_id)):
        st.markdown(f"**{label}: comfort picks left**")
        roster = lineups.get(tid) or current_roster(picks, tid)
        rows = []
        for role in ROLES:
            if role not in roster:
                continue
            player_id, name = roster[role]
            pool = comfort_pool(picks, player_id, locked)
            deep = pool[pool["games"] >= 2]
            top = pool.head(5)
            rows.append({
                "Role": ROLE_LABEL[role],
                "Player": name,
                "Champions left (2+ games)": f"{int((~deep['locked']).sum())} of {len(deep)}",
                "Top 5 by games (x = locked)": ", ".join(
                    f"{'x ' if lk else ''}{c} ({int(g)})"
                    for c, g, lk in zip(top.index, top["games"], top["locked"])),
            })
        st.dataframe(pd.DataFrame(rows), hide_index=True)



def show_fearless_history():
    team_name = teams.at[team_id, "name"]
    st.subheader("How Fearless drains comfort picks")
    st.caption("Share of picks that are one of the player's 5 most-played champions in the "
               "current filter, by game number in the series.")
    comfort, _ = comfort_by_game(picks)
    by_game = pd.DataFrame({
        "All teams": comfort.groupby("game_no")["top5"].mean() * 100,
        team_name: comfort[comfort["team_id"] == team_id].groupby("game_no")["top5"].mean() * 100,
    }).round(1)
    by_game.index = [f"Game {int(i)}" for i in by_game.index]
    st.bar_chart(by_game, stack=False)

    st.subheader("Replay one of their series")
    their_series = series_list(tg, team_id)
    if their_series.empty:
        st.info("No series in the current filter.")
    else:
        sid = st.selectbox("Series", list(their_series.index), key="replay_series",
                           format_func=lambda s: their_series.at[s, "label"])
        sp = comfort[comfort["series_id"] == sid].sort_values(["game_no", "seq"])
        rows, seen = [], 0
        for g_no, g in sp.groupby("game_no"):
            ours, theirs = g[g["team_id"] == team_id], g[g["team_id"] != team_id]
            rows.append({
                "Game": int(g_no),
                "Side": ours["side"].iloc[0] if len(ours) else "",
                "Result": ("Win" if ours["won"].iloc[0] else "Loss") if len(ours) else "",
                "Locked before game": seen,
                f"{team_name} picks": ", ".join(ours["champion"]),
                "Comfort picks": f"{int(ours['top5'].sum())}/5",
                "Opponent picks": ", ".join(theirs["champion"]),
            })
            seen += len(g)
        st.dataframe(pd.DataFrame(rows), hide_index=True)

# ======================================================== tab: macro (objectives + support roams)
def show_macro():
    team_name = teams.at[team_id, "name"]
    if objectives is None or roams is None:
        st.info("Run build_macro.py to see objective priority, jungle routes and support roams.")
    else:
        ot = macro.objective_table(objectives, tg)
        profile = macro.objective_profile(ot, team_id)
        summary = macro.objective_summary(ot, team_id)
        st.subheader("Objective priority")
        st.caption("From GRID event data: which team took each objective first. Expected % = how often "
                   "teams on the same sides get it. Side matters: red side takes the first dragon in "
                   f"{pct(summary['league_first_dragon_red'])} of games, blue side in only "
                   f"{pct(summary['league_first_dragon_blue'])}.")
        sentence = macro.objective_sentence(profile, team_name)
        if sentence:
            st.markdown(sentence)
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Opening objective: dragon", pct(summary["opening_dragon"]),
                  f"grubs {pct(summary['opening_grub'])}", delta_color="off")
        c2.metric("Void grubs per game", f"{summary['grubs']:.1f}",
                  f"league {summary['league_grubs']:.1f}", delta_color="off")
        c3.metric("First dragon on Blue side", pct(summary["first_dragon_blue"]),
                  f"league {pct(summary['league_first_dragon_blue'])}", delta_color="off")
        c4.metric("First dragon on Red side", pct(summary["first_dragon_red"]),
                  f"league {pct(summary['league_first_dragon_red'])}", delta_color="off")
        st.dataframe(profile, hide_index=True)

        st.subheader("Support roams")
        st.caption("Roam = the support leaves the bot side of the map (not to base) and reaches at least "
                   "the mid lane, between 3:00 and 14:00, from GRID position data. Games with a lane swap "
                   "are left out. Percentile = rank among supports with 20+ games.")
        rg = macro.roam_games(roams, tg)
        team_sups = rg[rg["team_id"] == team_id]
        if team_sups.empty:
            st.info("No support games for this team in the current filter.")
        else:
            names = picks[picks["role"] == "support"].drop_duplicates("player_id").set_index("player_id")["player"]
            sup_ids = list(team_sups.sort_values("date", ascending=False)["player_id"].drop_duplicates())
            sup_id = st.selectbox("Support", sup_ids, key="roam_support", format_func=lambda p: names.get(p, p))
            stats, league, ranks = macro.support_profile(rg, sup_id)

            def rank_note(key):
                return f"percentile {ranks[key]}" if ranks[key] is not None else "few games"
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Roams per game", f"{stats['roams']:.1f}", f"league {league['roams']:.1f} · {rank_note('roams')}",
                      delta_color="off")
            c2.metric("First roam (median)", macro.mmss(stats["first"]),
                      f"league {macro.mmss(league['first'])} · earliness {rank_note('first')}", delta_color="off")
            c3.metric("Roams before 8:00", f"{stats['lane']:.1f}", f"league {league['lane']:.1f}", delta_color="off")
            c4.metric("Roam kills / deaths per game", f"{stats['kills']:.2f} / {stats['deaths']:.2f}",
                      f"league {league['kills']:.2f} / {league['deaths']:.2f}", delta_color="off")
            st.caption(f"{stats['games']} games · {pct(stats['with_jungler'])} of roams with the jungler nearby · "
                       f"{pct(stats['top_side'])} go all the way to the top side.")
            st.markdown("**When do they roam?** Roams started per game, by minute")
            st.bar_chart(macro.roam_minutes(rg, sup_id), stack=False)
            with st.expander("League-wide: does roaming win games?"):
                out = macro.roam_outcomes(rg)
                st.markdown(
                    f"Timing alone doesn't: teams whose support first roamed before 6:00 won "
                    f"**{pct(out['early_win'])}** of {out['early_n']} games, later roamers "
                    f"**{pct(out['late_win'])}** of {out['late_n']}. What a roam gets does: win rate by the "
                    f"support's kills minus deaths while roaming (3:00-14:00):")
                st.dataframe(out["by_net"].reset_index().rename(columns={"net_roam_kills": "Net roam kills"}),
                             hide_index=True)
            with st.expander("League-wide: which support champions roam first?"):
                by_champ = macro.roam_by_champion(rg, picks)
                st.caption("Support champions with 10+ games (no lane swaps), earliest first roam first. "
                           "Engage supports leave lane earliest; enchanters stay longest.")
                st.dataframe(pd.DataFrame({
                    "Champion": by_champ.index, "Games": by_champ["games"].astype(int).values,
                    "First roam (median)": by_champ["first"].map(macro.mmss).values,
                    "Roams / game": by_champ["roams"].round(1).values,
                    "Roam kills / game": by_champ["kills"].round(2).values}), hide_index=True)

# ======================================================== tab: jungle routes
def show_jungle():
    team_name = teams.at[team_id, "name"]
    if jungle is None or jungle_paths is None:
        st.info("Run build_macro.py to see jungle routes.")
    else:
        jg = macro.jungle_games(jungle, picks, tg)
        team_jg = jg[jg["team_id"] == team_id]
        if team_jg.empty:
            st.info("No jungle games for this team in the current filter.")
        else:
            st.subheader(f"Jungle route: {team_name}")
            st.caption("Start camp = nearest camp at 1:30-1:52. Full clear = on the other half of the map "
                       "by 3:15. First gank = 6+ s next to an enemy laner in their lane, or a kill in a lane "
                       "the jungler took part in, between 2:15 and 10:00.")
            jg_names = team_jg.drop_duplicates("player_id", keep="last").set_index("player_id")["player"]
            jg_ids = list(team_jg.sort_values("date", ascending=False)["player_id"].drop_duplicates())
            c1, c2, c3 = st.columns(3)
            with c1:
                jg_id = st.selectbox("Jungler", jg_ids, key="jg_player", format_func=lambda p: jg_names.get(p, p))
            with c2:
                side = st.radio("Their side", ["blue", "red"], key="jg_side", horizontal=True, format_func=str.title)
            with c3:
                champ_options = ["any"] + list(team_jg[team_jg["player_id"] == jg_id]["champion"]
                                               .value_counts().index)
                champ = st.selectbox("Their jungle champion (if picked)", champ_options, key="jg_champ",
                                     format_func=lambda c: "Not picked yet" if c == "any" else c)
            prof = macro.jungler_profile(jg, jg_id, side)
            if prof is None:
                st.info(f"No games on the {side} side in the current filter.")
            else:
                pred = macro.predict_route(jg, jg_id, side, None if champ == "any" else champ)
                half = "top" if pred["start_top"] >= 0.5 else "bot"
                p_half = pred["start_top"] if half == "top" else 1 - pred["start_top"]
                lanes_no_none = pred["lanes"].drop("none")
                c1, c2 = st.columns(2)
                c3, c4 = st.columns(2)
                c1.metric("Predicted start", macro.camp_label(side, half),
                          f"{p_half * 100:.0f}% (league on {side}: "
                          f"{(pred['prior_top'] if half == 'top' else 1 - pred['prior_top']) * 100:.0f}%)",
                          delta_color="off")
                c2.metric("Most common first camp", prof["camps"].index[0], pct(prof["camps"].iloc[0]),
                          delta_color="off")
                c3.metric("Full clear", pct(prof["full_clear"]), f"invades at 1:30: {pct(prof['invade'])}",
                          delta_color="off")
                c4.metric("First gank (median)", macro.mmss(prof["gank_secs"]),
                          f"most likely {lanes_no_none.idxmax()} ({lanes_no_none.max() * 100:.0f}%)",
                          delta_color="off")
                st.markdown("**First gank lane**: predicted vs every jungler on this side")
                lanes_order = ["Top", "Mid", "Bot", "No gank by 10:00"]
                league_label = f"League on {side}"
                lane_long = pd.DataFrame({
                    "Lane": lanes_order * 2,
                    "Series": ["Predicted"] * 4 + [league_label] * 4,
                    "Share %": list((pred["lanes"].values * 100).round(0)) + list((pred["prior_lanes"].values * 100).round(0))})
                st.altair_chart(alt.Chart(lane_long).mark_bar().encode(
                    x=alt.X("Lane:N", sort=lanes_order, title=None, axis=alt.Axis(labelAngle=0)),
                    xOffset=alt.XOffset("Series:N", sort=["Predicted", league_label]),
                    y=alt.Y("Share %:Q"),
                    color=alt.Color("Series:N", sort=["Predicted", league_label], title=None,
                                    scale=alt.Scale(range=["#1f6feb", "#9db8e0"]),
                                    legend=alt.Legend(orient="bottom")),
                    tooltip=["Lane", "Series", "Share %"]).properties(height=240))
                paths_df = jungler_paths(jg, jungle_paths, jg_id, side)
                st.altair_chart(map_chart(paths_df, f"{jg_names.get(jg_id, '')} on {side} side: first clear in the "
                                                    f"last {paths_df[['series_id', 'game']].drop_duplicates().shape[0]} "
                                                    "games (1:30 to 3:15)"), theme=None)
                st.caption("Blue base bottom-left, red base top-right. Positions every 3 s. Dots mark where each route "
                           "was at 3:15, or where it ended early with a recall or a death.")
                camps_table = prof["camps"].rename("Share").reset_index()
                camps_table.columns = ["Start camp", "Share %"]
                camps_table["Share %"] = (camps_table["Share %"] * 100).round(0)
                st.dataframe(camps_table, hide_index=True)
                with st.expander("How reliable is the start prediction?"):
                    bt = macro.route_backtest(jg)
                    if bt:
                        st.markdown(
                            f"Replaying {bt['games']} games in date order, using only earlier games: the "
                            f"predicted start half was right **{pct(bt['acc_model'])}** of the time, against "
                            f"**{pct(bt['acc_base'])}** for always guessing the side's usual start "
                            f"(log loss {bt['logloss_model']:.3f} vs {bt['logloss_base']:.3f}). Pro junglers "
                            "change their route game to game, so treat this as a lean, not a call.")

# ======================================================== tab: one-click report
def show_report():
    st.subheader("One-click pre-match report")
    st.caption("Draft tendencies, ban targets, objectives, jungle route and support roams for the team in the "
               "sidebar, on one page. Download it and open it in any browser, or print it to PDF.")
    st.download_button("Download the report (HTML)", report_html, file_name=report_file, mime="text/html",
                       key="report_download_tab")
    if hasattr(st, "iframe"):          # Streamlit 1.5x+
        st.iframe(report_html, height=1500)
    else:
        import streamlit.components.v1 as components
        components.html(report_html, height=1500, scrolling=True)

# ======================================================== tab 3: meta by patch
def show_meta():
    st.subheader("How the meta moved")
    st.caption(f"Patch = game version: 15.xx is 2025 and 16.xx is 2026 (15.06 is patch 25.06). "
               f"Only patches with at least {MIN_PATCH_GAMES} games in the current filter. "
               f"% = share of teams per game.")
    meta = meta_by_patch(tg)
    if meta.empty:
        st.info("Not enough games per patch in the current filter.")
        return
    st.line_chart(meta[["Lane swap %", "Ranged top %"]])
    st.dataframe(meta.reset_index().rename(columns={"patch_label": "Patch"}), hide_index=True)

    st.subheader("Champion priority on one patch")
    st.caption("Presence = share of games where the champion was picked or banned. "
               "With a role chosen, picks count that role only and bans count every ban.")
    patch_list = list(meta.index)
    patch = st.selectbox("Patch", patch_list[::-1],
                         format_func=lambda p: f"{p} ({int(meta.at[p, 'Games'])} games)")
    meta_role = st.selectbox("Role", ["all"] + ROLES, key="meta_role",
                             format_func=lambda r: "All roles" if r == "all" else ROLE_LABEL[r])
    table = champion_meta(df, patch, meta_role)
    position = patch_list.index(patch)
    prev = patch_list[position - 1] if position > 0 else None
    shown = pd.DataFrame({
        "Champion": table.index,
        "Role": table["Role"].values,
        "Presence %": table["Presence %"].round(0).values,
        "Picks": table["Picks"].astype(int).values,
        "Bans": table["Bans"].astype(int).values,
        "Win %": table["Win %"].round(0).values,
    })
    if prev:
        before = champion_meta(df, prev, meta_role)["Presence %"]
        change = table["Presence %"] - before.reindex(table.index).fillna(0)
        shown[f"vs {prev} (pts)"] = change.round(0).values
    st.dataframe(shown.head(30), hide_index=True)

    st.subheader("Does counter-picking win the lane?")
    st.caption("For each role: the lane's net-worth lead at 14:00 and the win-rate edge for the team that "
               "picked its laner after the enemy's laner (the counter-pick). Blue side wins more on its own, "
               "so the side advantage is removed. ± = one standard error.")
    if lane_gold is None:
        st.info("Run build_macro.py to see this.")
    else:
        cp = macro.counter_pick_value(picks, lane_gold)
        if len(cp):
            biggest = cp.loc[cp["Lane gold at 14:00"].abs().idxmax()]
            st.markdown(f"On average in pro play a counter-pick is worth at most "
                        f"**{abs(biggest['Lane gold at 14:00'])} gold** at 14:00 in any role ({biggest['Role']}), "
                        "within about two standard errors of zero. Pros tend to blind-pick safe champions, and a "
                        "specific matchup can still matter, but on this evidence the Draft room ranks contested "
                        "picks first and does not save a role only to counter it.")
            st.dataframe(cp, hide_index=True)


# ======================================================== draft room

def board_html(state, headers):
    """The draft board: bans and picks per draft position (first pick on the left), the next slot
    highlighted. headers: draft position ("blue" = first pick) -> (team name, map side)."""
    rows = {side: {"ban": [], "pick": []} for side in ("blue", "red")}
    for slot in state.board():
        rows[slot["side"]][slot["action"]].append(slot)

    def cell(slot):
        cls = "slot" + (" ban" if slot["action"] == "ban" else "") + (" next" if slot["next"] else "")
        text = html_escape(slot["champion"]) if slot["champion"] else ""
        return f'<div class="{cls}"><small>{slot["slot"]}</small><b>{text}</b></div>'

    cols = []
    for side, order in (("blue", "first pick"), ("red", "second pick")):
        name, map_side = headers[side]
        dot = "var(--blue-side)" if map_side == "blue" else "var(--red-side)"
        bans = "".join(cell(s) for s in rows[side]["ban"])
        picks_ = "".join(cell(s) for s in rows[side]["pick"])
        cols.append(f'<div><div class="team"><i style="background:{dot}"></i>{html_escape(name)}</div>'
                    f'<div class="sub">{map_side.title()} side, {order}</div>'
                    f'<div class="cols"><div><div class="head">Bans</div>{bans}</div>'
                    f'<div><div class="head">Picks</div>{picks_}</div></div></div>')
    return f'<div class="board">{cols[0]}{cols[1]}</div>'


def sentence(why):
    """'may be gone (23%); Zven: 4 recent games' -> 'May be gone (23%). Zven: 4 recent games.'"""
    parts = [p.strip() for p in str(why).split(";") if p.strip()]
    return " ".join(p[0].upper() + p[1:] + ("" if p.endswith(".") else ".") for p in parts)


def team_lineup(tid):
    roster = current_roster(picks, tid)
    return {"team_id": tid, "roster": {r: pid for r, (pid, _) in roster.items()},
            "names": {r: str(name).strip() for r, (_, name) in roster.items()}}


def clean(table):
    """Advice table for display: the reason right after the champion, internal columns dropped."""
    shown = table.rename(columns={"Taken or banned before your next pick": "Gone before your next pick"})
    first = [c for c in ("Champion", "Role", "Why") if c in shown.columns]
    rest = [c for c in shown.columns if c not in first and not c.startswith("_") and c != "Lock-now score"]
    return shown[first + rest]


def show_table(table):
    st.dataframe(table, hide_index=True,
                 column_config={"Why": st.column_config.TextColumn("Why", width="large")})


def show_draft_alerts(state, them, their_map_side, model, tg_=None, picks_=None):
    """What their picks mean for the early game: expected roam timing and jungle route.
    tg_/picks_: the games it may learn from (earlier games only in a replay)."""
    tg_ = tg if tg_ is None else tg_
    picks_ = picks if picks_ is None else picks_
    if not state.picks[state.their]:
        return
    _, taken = draft.open_roles(state.picks[state.their], model)
    notes = []
    if roams is not None and "support" in taken.values():
        champ = next(c for c, r in taken.items() if r == "support")
        rg = macro.roam_games(roams, tg_)
        by_champ = macro.roam_by_champion(rg, picks_)
        league_first = rg["first_roam_secs"].median()
        player_id = them["roster"].get("support")
        prof = macro.support_profile(rg, player_id) if player_id else None
        text = ""
        if champ in by_champ.index:
            first = by_champ.at[champ, "first"]
            early = ", one of the early roamers" if first < league_first - 30 else ""
            text += (f"First roam at a median of **{macro.mmss(first)}** on this champion "
                     f"({int(by_champ.at[champ, 'games'])} pro games, all supports {macro.mmss(league_first)}){early}. ")
        if prof:
            text += f"{them['names'].get('support', 'Their support')} roams first at {macro.mmss(prof[0]['first'])} overall."
        if text:
            notes.append((f"Their support, {champ}", ui.html(text.strip())))
    if jungle is not None and "jungle" in taken.values() and them["roster"].get("jungle"):
        champ = next(c for c, r in taken.items() if r == "jungle")
        jg = macro.jungle_games(jungle, picks_, tg_)
        pred = macro.predict_route(jg, them["roster"]["jungle"], their_map_side, champ)
        half = "top" if pred["start_top"] >= 0.5 else "bot"
        p = pred["start_top"] if half == "top" else 1 - pred["start_top"]
        lanes = pred["lanes"].drop("none")
        notes.append((f"Their jungler, {champ}",
                      ui.html(f"{them['names'].get('jungle', 'Their jungler')} on {their_map_side} side leans to a "
                              f"**{macro.camp_label(their_map_side, half).lower()}** start ({p:.0%}). The first "
                              f"gank most likely goes **{lanes.idxmax()}** ({lanes.max():.0%}).")))
    if notes:
        ui.heading("What their picks mean for the early game")
        ui.tiles(notes, columns=2)


LIVE, REPLAY = "Live draft", "Replay a past draft"


def history_before(cutoff):
    """Drafts, team games and picks the draft room may use. In a replay that is only the games
    played before the replayed one, so alerts and support rules can't see the future either."""
    if cutoff is None:
        return df, tg, picks
    return df[df["date"] < cutoff], tg[tg["date"] < cutoff], picks[picks["date"] < cutoff]


def game_lineup(game_rows, tid):
    """Roster of one team in one past game (role -> player)."""
    p = game_rows[(game_rows["team_id"] == tid) & (game_rows["action"] == "pick") & game_rows["role"].isin(ROLES)]
    return {"team_id": tid, "roster": dict(zip(p["role"], p["player_id"])),
            "names": {r: str(n).strip() for r, n in zip(p["role"], p["player"])}}


def lock_in():
    choice = st.session_state.get("slot_choice")
    if choice:
        st.session_state.setdefault("draft_seq_list", []).append(choice)
    st.session_state["slot_choice"] = None


def undo_slot():
    if st.session_state.get("draft_seq_list"):
        st.session_state["draft_seq_list"].pop()
    st.session_state["slot_choice"] = None


def reset_draft():
    st.session_state["draft_seq_list"] = []
    st.session_state["slot_choice"] = None


def live_entry(seq, locked, model, our_side):
    """Live draft: enter the next slot. Shown under the advice, so the next step is always right there."""
    if len(seq) < len(draft.ORDER):
        side, action = draft.ORDER[len(seq)]
        who = "your" if side == our_side else f"{teams.at[team_id, 'name']}'s"
        used = set(seq) | set(locked)
        options = ([draft.NO_BAN] if action == "ban" else []) + [c for c in model.champions if c not in used]
        c1, c2, c3, c4 = st.columns([3.4, 1, 1, 1], vertical_alignment="bottom")
        with c1:
            st.selectbox(f"What was locked in {draft.LABELS[len(seq)]}, {who} {action}?", options, index=None,
                         key="slot_choice", placeholder="Choose a champion")
        with c2:
            st.button("Lock in", type="primary", on_click=lock_in, key="lock_in", width="stretch",
                      disabled=st.session_state.get("slot_choice") is None)
    else:
        c3, c4 = st.columns(2)
    with c3:
        st.button("Undo", on_click=undo_slot, key="undo_slot", width="stretch", disabled=not seq)
    with c4:
        st.button("Start over", on_click=reset_draft, key="reset_draft", width="stretch", disabled=not seq)


def step_replay(delta, total):
    st.session_state["replay_step"] = min(max(st.session_state.get("replay_step", 6) + delta, 0), total)


def live_setup():
    options = list(teams.index)
    default_you = next((i for i, tid in enumerate(options) if "cloud9" in str(teams.at[tid, "name"]).lower()), 0)
    c1, c2, c3, c4 = st.columns([1.7, 1, 1.5, 1])
    with c1:
        your_id = st.selectbox("Your team", options, index=default_you, key="your_team",
                               format_func=lambda tid: teams.at[tid, "name"])
    with c2:
        our_map = st.radio("Your side", ["blue", "red"], key="our_side", horizontal=True, format_func=str.title)
    with c3:
        order = st.radio("Draft order", ["First pick", "Second pick"], key="our_order", horizontal=True,
                         help="Riot's First Selection rule (2026): a team chooses either the side or the draft "
                              "order, so red side can pick first (14% of games in the data).")
    with c4:
        game_no = st.selectbox("Game in the series", [1, 2, 3, 4, 5], key="game_no")
    our_side = "blue" if order == "First pick" else "red"   # position in the draft order
    model = pick_model(df)
    locked = []
    if game_no > 1:
        locked = st.multiselect("Fearless: champions picked in earlier games of this series (both teams)",
                                model.champions, key="locked")
    seq = list(st.session_state.get("draft_seq_list", []))
    return {"your_id": your_id, "our_side": our_side, "our_map": our_map, "game_no": game_no,
            "locked": locked, "seq": seq, "cutoff": None,
            "model": model, "us": team_lineup(your_id), "them": team_lineup(team_id), "actual": None}


def replay_setup():
    """Step through a real past draft of the opponent. The model only sees games played before it."""
    their_series = series_list(tg, team_id)
    if their_series.empty:
        st.info("No series for this team in the current filter.")
        return None
    c1, c2 = st.columns([3, 1])
    with c1:
        sid = st.selectbox("Series", list(their_series.index), key="replay_draft_series",
                           format_func=lambda s: their_series.at[s, "label"])
    games_ = sorted(df.loc[df["series_id"] == sid, "game"].unique(), key=int)
    with c2:
        game = st.selectbox("Game", games_, key="replay_game")
    g = df[(df["series_id"] == sid) & (df["game"] == game)]
    mine = g[g["team_id"] == team_id].iloc[0]
    by_seq = dict(zip(g["seq"].astype(int), g["champion"]))
    actual = [by_seq.get(i, draft.NO_BAN) for i in range(1, len(draft.ORDER) + 1)]
    total = len(actual)
    if "replay_step" not in st.session_state:
        st.session_state["replay_step"] = 6
    b1, b2, b3 = st.columns([1, 5, 1], vertical_alignment="center")
    with b1:
        st.button("Back", on_click=step_replay, args=(-1, total), key="step_back", width="stretch",
                  disabled=st.session_state["replay_step"] <= 0)
    with b3:
        st.button("Next", on_click=step_replay, args=(1, total), key="step_next", width="stretch", type="primary",
                  disabled=st.session_state["replay_step"] >= total)
    with b2:
        step = st.slider("Draft step", 0, total, key="replay_step", label_visibility="collapsed")
    earlier = df[(df["series_id"] == sid) & (df["game"].astype(int) < int(game)) & (df["action"] == "pick")]
    history = df[df["date"] < mine["date"]]
    model = pick_model(history if len(history) else df)
    st.caption(f"Game {game} on {mine['date']:%Y-%m-%d}, patch {mine['patch_label']}. The model is built only from "
               f"the {history.drop_duplicates(['series_id', 'game']).shape[0]:,} games played before this one.")
    first_team = g.loc[g["seq"].astype(int).idxmin(), "team_id"]
    our_side = "blue" if first_team == mine["opponent_id"] else "red"   # position in the draft order
    return {"your_id": mine["opponent_id"], "our_side": our_side, "our_map": draft.other(mine["side"]),
            "game_no": int(game), "cutoff": mine["date"],
            "locked": list(earlier["champion"]), "seq": actual[:step], "model": model,
            "us": game_lineup(g, mine["opponent_id"]), "them": game_lineup(g, team_id), "actual": actual}


def show_what_happened(setup, state, model, weights, unavailable):
    """Replay only: the real next action, and where the model had ranked it."""
    actual = setup["actual"]
    if actual is None or state.done:
        return
    real = actual[state.step]
    if real == draft.NO_BAN or real not in model.index:
        replay_result(f"What actually happened: {html_escape(real)}.", len(actual))
        return
    us, them = setup["us"], setup["them"]
    if state.next_action == "pick":
        team = us if state.next_side == state.our else them
        open_r, _ = draft.open_roles(state.picks[state.next_side], model)
        dist = model.distribution(team["team_id"], team["roster"], len(state.picks[state.next_side]) + 1,
                                  open_r, unavailable, weights)
    elif state.next_side == state.our:   # our ban: ranked by what they would pick
        open_r, _ = draft.open_roles(state.picks[state.their], model)
        dist = model.distribution(them["team_id"], them["roster"], len(state.picks[state.their]) + 1,
                                  open_r, unavailable, weights)
    else:
        table = draft.their_ban(model, weights, state, us, unavailable, top=len(model.champions), them=them)
        dist = pd.Series(table["Chance %"].values, index=table["Champion"])
    rank = list(dist.index).index(real) + 1 if real in dist.index else None
    if rank == 1:
        where = '<span class="hit">the app\'s top guess</span>'
    else:
        where = f"#{rank} on the app's list" if rank else "not on the app's list"
    replay_result(f"What actually happened: <b>{html_escape(real)}</b>, {where}.", len(actual))


def replay_result(markup, total):
    """The real action, with a Next button beside it so the replay can go on without scrolling up."""
    c1, c2 = st.columns([5, 1], vertical_alignment="center")
    with c1:
        ui.result(markup)
    with c2:
        st.button("Next turn", on_click=step_replay, args=(1, total), key="step_next_2", type="primary",
                  width="stretch")


def show_first_selection(your_id, your_name, them_name):
    """Before the draft: under First Selection, take the side or the pick order?"""
    tg26 = draft.first_selection(df)
    if tg26 is None or tg26.empty:
        return
    with st.expander("Before the draft: First Selection, take the side or the pick order?"):
        st.caption("Riot's First Selection rule (2026): the team with the choice takes either the side or the "
                   "draft order, and the other team gets the remaining option. Games since 1 Jan 2026 in the "
                   "current filter.")
        sentence, table = draft.first_selection_advice(tg26)
        st.markdown(sentence)
        st.dataframe(table, hide_index=True)
        records = {name: draft.team_side_record(tg26, tid) for name, tid in ((your_name, your_id), (them_name, team_id))}
        st.markdown("**Each team's 2026 results** (win rate of games)")
        st.dataframe(pd.DataFrame(records).T.reset_index().rename(columns={"index": "Team"}), hide_index=True)


def show_draft_room():
    them_name = str(teams.at[team_id, "name"])
    ui.section("Draft room", f"Enter the draft against {them_name} as it happens, or replay one of their past "
                             "games to see what the app would have said at each turn.")
    source = st.radio("Draft source", [LIVE, REPLAY], key="draft_source", horizontal=True,
                      label_visibility="collapsed")
    setup = live_setup() if source == LIVE else replay_setup()
    if setup is None:
        return
    your_id, our_side, game_no, locked, seq, model = (setup[k] for k in ("your_id", "our_side", "game_no",
                                                                           "locked", "seq", "model"))
    our_map = setup["our_map"]
    h_df, h_tg, h_picks = history_before(setup.get("cutoff"))
    your_name = str(teams.at[your_id, "name"]) if your_id in teams.index else "Your team"
    backtest = load_backtest(str(PICK_BACKTEST), file_stamp(PICK_BACKTEST))
    weights = backtest["weights"] if backtest else None
    show_first_selection(your_id, your_name, them_name)
    state = draft.DraftState(seq, our_side)
    headers = {our_side: (your_name, our_map), draft.other(our_side): (them_name, draft.other(our_map))}
    st.markdown(board_html(state, headers), unsafe_allow_html=True)
    if our_map != our_side:
        st.caption("Slots are named by draft order, as in pro drafts before 2026: B1-B5 belong to the first-pick "
                   "team and R1-R5 to the second, whichever side each team plays on.")

    us, them = setup["us"], setup["them"]
    unavailable = state.unavailable(locked)
    if state.done:
        ui.result("The draft is complete. The early-game notes below are based on their five picks.")
    else:
        label = draft.LABELS[state.step]
        ours = state.next_side == our_side
        if ours and state.next_action == "pick":
            ctx = support_ctx(model, h_df)
            general, sup = draft.support_advice(model, weights, state, us, them, unavailable, ctx)
            lock, wait, note = draft.pick_advice(model, weights, state, us, them, unavailable, ctx)
            if len(lock):
                top = lock.iloc[0]
                ui.move(f"Your pick, {label}", f"Lock {top['Champion']}",
                        ui.html(f"{top['Role']} for {top['Player']}. {sentence(top['Why'])} "
                                f"{top['Fit %']:.0f}% likely for your team here."))
            ui.names("Also worth locking now", list(lock["Champion"].iloc[1:]))
            ui.names("Can wait until your next pick", list(wait["Champion"]) if len(wait) else [])
            st.caption(note)
            if general or (len(sup) and sup["Why"].str.contains("strongest|build the comp").any()):
                with st.container(key="support_rules"):
                    st.markdown("**Support rules** (from a support main: lock the support early when supports have "
                                "little impact this meta, when one of the strongest is still open, or when your support "
                                "plans an off-meta or role-limited champion they have played)")
                    lines = [f"- {g}" for g in general]
                    games_col = next((c for c in sup.columns if c.endswith("recent games")), None)
                    for r in sup.to_dict("records"):
                        games = r.get(games_col)
                        n = round(games) if games is not None and games == games else 0
                        games_text = f", {n} recent game{'s' if n != 1 else ''}" if n else ""
                        lines.append(f"- **{r['Champion']}** ({r['Fit %']}% likely for your team{games_text}): "
                                     f"{r['Why']}")
                    st.markdown("\n".join(lines))
            with st.expander("See every option"):
                st.markdown("**Lock now**: good fits the opponent may take or ban before your next pick")
                show_table(clean(lock))
                if len(wait):
                    st.markdown("**Can wait**: good fits that are unlikely to be gone by your next pick")
                    show_table(clean(wait))
                st.caption("On average a counter pick won almost no lane gold in pro play (see Meta by patch in "
                           "Pre-match prep), so contested picks come first and no role is held back only to "
                           "counter it.")
        elif ours:
            bans = draft.ban_advice(model, weights, state, them, unavailable)
            if len(bans):
                top = bans.iloc[0]
                why = sentence(top["Why"]).replace("Their likely next pick", f"{them_name}'s most likely next pick")
                ui.move(f"Your ban, {label}", f"Ban {top['Champion']}", ui.html(f"{top['Role']}. {why}"))
                ui.names("Other ban options", list(bans["Champion"].iloc[1:]))
            with st.expander("See every option"):
                st.markdown(f"**Ban suggestions**: what {them_name} is most likely to pick next")
                show_table(bans)
        elif state.next_action == "pick":
            table, open_r = draft.their_pick(model, weights, state, them, unavailable)
            ui.heading(f"{them_name}'s pick, {label}",
                       f"Their most likely picks. Roles still open: {', '.join(ROLE_LABEL[r] for r in open_r)}.")
            ui.likely([(r["Champion"], f"{r['Role']}, {r['Their player']}", r["Chance %"] / 100)
                       for r in table.head(5).to_dict("records")])
            if backtest:
                t = backtest["test"]
                st.caption(f"Tested on {t['picks']:,} real pro picks, each predicted only from earlier games: the real "
                           f"pick was the top guess {pct(t['top1'])} of the time, in the top 5 {pct(t['top5'])} and "
                           f"in the top 10 {pct(t['top10'])}.")
            with st.expander("See the full list"):
                st.dataframe(table, hide_index=True)
        else:
            table = draft.their_ban(model, weights, state, us, unavailable, them=them)
            ui.heading(f"{them_name}'s ban, {label}",
                       f"What they may ban, from recent ban rates, what your team is likely to want, and "
                       f"{them_name}'s own ban habits.")
            ui.likely([(r["Champion"], "", r["Chance %"] / 100) for r in table.head(5).to_dict("records")])
            if backtest and "bans" in backtest:
                b = backtest["bans"]["with_habits"]
                st.caption(f"Tested on {b['bans']:,} real pro bans, each predicted only from earlier games: the real "
                           f"ban was the top guess {pct(b['top1'])} of the time and in the top 5 {pct(b['top5'])}.")
            with st.expander("See the full list"):
                st.dataframe(table, hide_index=True)
    if source == LIVE:
        live_entry(seq, locked, model, our_side)
    show_what_happened(setup, state, model, weights, unavailable)
    show_draft_alerts(state, them, draft.other(our_map), model, h_tg, h_picks)

    with st.expander("Off-meta pocket picks for your players (for reference)"):
        st.caption("Champions a player has 3+ games and a 60%+ win rate on in the current filter, that the league "
                   "picked or banned in under 10% of games in the last 30 days. Small samples: a surprise option, "
                   "not a recommendation.")
        pocket = draft.pocket_picks(h_picks, model, us["names"], us["roster"], unavailable)
        if len(pocket):
            st.dataframe(pocket, hide_index=True)
        else:
            st.info("No pocket picks in the current filter.")

    with st.expander(f"Between games: what each player has left after game {game_no}"):
        st.caption("Fearless Draft: once a champion is picked in a series, neither team can pick it again "
                   "(in all 745 series in the data, no champion was ever picked twice).")
        lineups = {t["team_id"]: {r: (pid, t["names"].get(r, pid)) for r, pid in t["roster"].items()}
                   for t in (us, them)}
        show_series_planner(your_id, locked + [c for c in state.sequence if c != draft.NO_BAN and c in
                                               state.picks["blue"] + state.picks["red"]], lineups, h_picks)


@st.cache_resource
def _support_ctx(model_id, df, _model, champs):
    return draft.support_context(df, _model, champs)


def support_ctx(model, drafts=None):
    """Support-rule context for this model (each replay date has its own model and history)."""
    return _support_ctx(id(model), df if drafts is None else drafts, model, champs)


# ======================================================== page
if mode == PREP:
    show_overview(report_ctx)
    ui.section("All the numbers", "Every table and chart behind the overview, for when you want to check.")
    t_team, t_macro, t_jungle, t_fearless, t_meta, t_report = st.tabs(
        ["Team scouting", "Macro", "Jungle", "Fearless history", "Meta by patch", "Report"])
    with t_team:
        show_team_scouting()
    with t_macro:
        show_macro()
    with t_jungle:
        show_jungle()
    with t_fearless:
        show_fearless_history()
    with t_meta:
        show_meta()
    with t_report:
        show_report()
else:
    show_draft_room()
