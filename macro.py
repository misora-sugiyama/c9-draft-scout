"""
Macro scouting from the tables build_macro.py writes: objective priority, jungle routes
(with a route prediction for the opponent's jungler) and support roams.

Plain pandas, no Streamlit, so app.py and report.py can share it.
"""
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

KEYS = ["series_id", "game", "team_id"]
IDS = {"series_id": str, "game": str, "team_id": str, "player_id": str}

FIRSTS = {"kill": "First blood", "scuttle": "First scuttle crab", "dragon": "First dragon",
          "grub": "First void grub", "herald": "Rift Herald", "tower": "First tower",
          "atakhan": "Atakhan", "baron": "First baron"}
GANK_LANES = ["top", "mid", "bot", "none"]
SMOOTHING = 5  # prior games added to a player's own history in the route prediction


def mmss(secs):
    return "–" if secs is None or pd.isna(secs) else f"{int(secs) // 60}:{int(secs) % 60:02d}"


def read(path, **dtypes):
    if not Path(path).exists():
        return None
    return pd.read_csv(path, dtype={**IDS, **dtypes})


# ---------------------------------------------------------------- objectives

def objective_table(objectives, tg):
    """One row per team per game (the games in tg): who got each 'first', when, and counts."""
    out = tg[KEYS + ["team", "side", "won", "date"]].copy()
    o = objectives
    for kind in FIRSTS:
        first = (o[o["kind"] == kind].sort_values("secs")
                 .drop_duplicates(["series_id", "game"])[["series_id", "game", "team_id", "secs"]]
                 .rename(columns={"team_id": "taker", "secs": f"{kind}_secs"}))
        out = out.merge(first, on=["series_id", "game"], how="left")
        out[f"first_{kind}"] = (out["taker"] == out["team_id"]).astype(float).where(out["taker"].notna())
        out = out.drop(columns="taker")
    for kind in ("grub", "dragon"):
        counts = o[o["kind"] == kind].groupby(KEYS).size().rename(f"{kind}s")
        out = out.join(counts, on=KEYS)
        out[f"{kind}s"] = out[f"{kind}s"].fillna(0)
    opening = (o[o["kind"].isin(["dragon", "grub"])].sort_values("secs").drop_duplicates(KEYS)
               [KEYS + ["kind", "secs"]].rename(columns={"kind": "opening", "secs": "opening_secs"}))
    return out.merge(opening, on=KEYS, how="left")


def objective_profile(ot, team_id):
    """Per objective: how often the team gets it vs what the league gets on the same sides."""
    t = ot[ot["team_id"] == team_id]
    rows = []
    for kind, label in FIRSTS.items():
        col = f"first_{kind}"
        if t[col].notna().sum() == 0:
            continue
        expected = t["side"].map(ot.groupby("side")[col].mean()).mean()
        taken = t[t[col] == 1]
        rows.append({
            "Objective": label,
            "Team %": round(t[col].mean() * 100),
            "Expected %": round(expected * 100),
            "Diff (pts)": round((t[col].mean() - expected) * 100),
            "Median time": mmss(taken[f"{kind}_secs"].median()),
            "Win % when they get it": round(taken["won"].mean() * 100) if len(taken) else None,
        })
    return pd.DataFrame(rows)


def objective_summary(ot, team_id):
    """Headline numbers: opening objective split, grubs and dragons per game, side split."""
    t = ot[ot["team_id"] == team_id]
    opening = t["opening"].value_counts(normalize=True)
    return {
        "games": len(t),
        "opening_dragon": opening.get("dragon", 0.0),
        "opening_grub": opening.get("grub", 0.0),
        "grubs": t["grubs"].mean(), "league_grubs": ot["grubs"].mean(),
        "dragons": t["dragons"].mean(), "league_dragons": ot["dragons"].mean(),
        "first_dragon_blue": t.loc[t["side"] == "blue", "first_dragon"].mean(),
        "first_dragon_red": t.loc[t["side"] == "red", "first_dragon"].mean(),
        "league_first_dragon_blue": ot.loc[ot["side"] == "blue", "first_dragon"].mean(),
        "league_first_dragon_red": ot.loc[ot["side"] == "red", "first_dragon"].mean(),
    }


def objective_sentence(profile, team_name):
    p = profile.dropna(subset=["Diff (pts)"])
    if p.empty:
        return None
    row = p.loc[p["Diff (pts)"].abs().idxmax()]
    more = "more" if row["Diff (pts)"] > 0 else "less"
    name = row["Objective"]
    name = name if name in ("Atakhan", "Rift Herald") else name.lower()   # proper names keep their capitals
    return (f"Biggest objective tendency: **{team_name}** gets **{name}** in "
            f"**{row['Team %']}%** of games, {abs(row['Diff (pts)'])} pts {more} often than "
            f"teams on the same sides ({row['Expected %']}%).")


# ---------------------------------------------------------------- jungle

def jungle_games(jungle, picks, tg):
    """Jungler rows for the games in tg, with the jungle champion, date and patch."""
    champ = (picks[picks["role"] == "jungle"].drop_duplicates(KEYS)
             [KEYS + ["champion", "player"]])
    j = jungle.merge(tg[KEYS + ["team", "opponent", "won", "date", "patch_label"]], on=KEYS)
    j = j.merge(champ, on=KEYS, how="left")
    j["full_clear"] = (j["start_half"] != j["half_315"]).where(
        j["start_half"].isin(["top", "bot"]) & j["half_315"].isin(["top", "bot"]))
    j["gank_lane"] = j["first_gank_lane"].fillna("none")
    return j.sort_values(["date", "series_id", "game"])


def jungler_profile(jg, player_id, side):
    """Start camps, full-clear rate and first gank for one jungler on one side."""
    j = jg[(jg["player_id"] == player_id) & (jg["side"] == side)]
    if j.empty:
        return None
    ganked = j[j["gank_lane"] != "none"]
    return {
        "games": len(j),
        "start_top": (j["start_half"] == "top").mean(),
        "camps": j["start_camp"].value_counts(normalize=True),
        "invade": (j["start_owner"] == "enemy").mean(),
        "full_clear": j["full_clear"].mean(),
        "gank_lanes": j["gank_lane"].value_counts(normalize=True).reindex(GANK_LANES, fill_value=0),
        "gank_secs": ganked["first_gank_secs"].median(),
        "gank_before_4": (j["first_gank_secs"] < 240).mean(),
    }


def _shrunk(rows, prior, mask=None):
    """(sum of outcomes + SMOOTHING x prior) / (n + SMOOTHING) - a player's own rate, pulled
    toward the prior when they have few games."""
    n = len(rows)
    return (np.asarray(rows, dtype=float).sum(axis=0) + SMOOTHING * prior) / (n + SMOOTHING)


def predict_route(jg, player_id, side, champion=None):
    """Probability the jungler starts on the top half, and of each first-gank lane.
    Average of three estimates (player, champion and current patch, each on this side),
    each shrunk toward the side's league rate. Tested in route_backtest()."""
    on_side = jg[jg["side"] == side]
    known = on_side[on_side["start_half"].isin(["top", "bot"])]
    prior_top = (known["start_half"] == "top").mean()
    prior_lane = on_side["gank_lane"].value_counts(normalize=True).reindex(GANK_LANES, fill_value=0).values
    latest = on_side["patch_label"].dropna().max() if len(on_side) else None
    groups = {"player": on_side["player_id"] == player_id,
              "patch": on_side["patch_label"] == latest}
    if champion:
        groups["champion"] = on_side["champion"] == champion
    tops, lanes, sizes = [], [], {}
    for name, m in groups.items():
        k = known[m.reindex(known.index, fill_value=False)]
        tops.append(_shrunk((k["start_half"] == "top").values, prior_top))
        onehot = pd.get_dummies(on_side.loc[m, "gank_lane"]).reindex(columns=GANK_LANES, fill_value=0)
        lanes.append(_shrunk(onehot.values.reshape(-1, len(GANK_LANES)), prior_lane))
        sizes[name] = int(m.sum())
    return {"start_top": float(np.mean(tops)), "prior_top": float(prior_top),
            "lanes": pd.Series(np.mean(lanes, axis=0), index=GANK_LANES),
            "prior_lanes": pd.Series(prior_lane, index=GANK_LANES), "sample_sizes": sizes}


def route_backtest(jg):
    """Walk through games in date order and predict each start side from earlier games only
    (same three estimates as predict_route). Compares with always guessing the side's usual start."""
    rows = jg[jg["start_half"].isin(["top", "bot"])]
    hist = defaultdict(lambda: [0.0, 0])
    side_hist = defaultdict(lambda: [1.0, 2])
    hits_model = hits_base = n = 0
    log_model = log_base = 0.0
    warmup = int(len(rows) * 0.3)
    for i, r in enumerate(rows.itertuples()):
        y = r.start_half == "top"
        s = side_hist[r.side]
        prior = s[0] / s[1]
        estimates = []
        for key in (("p", r.player_id, r.side), ("c", r.champion, r.side), ("v", r.patch_label, r.side)):
            h = hist[key]
            estimates.append((h[0] + SMOOTHING * prior) / (h[1] + SMOOTHING))
        p = float(np.mean(estimates))
        if i >= warmup:
            n += 1
            hits_model += (p >= 0.5) == y
            hits_base += (prior >= 0.5) == y
            log_model -= np.log(p if y else 1 - p)
            log_base -= np.log(prior if y else 1 - prior)
        for key in (("p", r.player_id, r.side), ("c", r.champion, r.side), ("v", r.patch_label, r.side)):
            hist[key][0] += y
            hist[key][1] += 1
        s[0] += y
        s[1] += 1
    if not n:
        return None
    return {"games": n, "acc_model": hits_model / n, "acc_base": hits_base / n,
            "logloss_model": log_model / n, "logloss_base": log_base / n}


def camp_label(side, half):
    """The camps on each half for each side, e.g. blue + top -> 'Blue buff side'."""
    blue_buff_half = "top" if side == "blue" else "bot"
    return "Blue buff side" if half == blue_buff_half else "Red buff side"


# ---------------------------------------------------------------- support roams

def roam_games(roams, tg):
    """Support rows for the games in tg with a standard lane setup (no lane swap)."""
    cols = KEYS + ["team", "won", "date", "lane_setup"]
    r = roams.merge(tg[[c for c in cols if c in tg.columns]], on=KEYS)
    if "lane_setup" in r.columns:
        r = r[r["lane_setup"] == "standard"]
    times = r["roam_times"].fillna("").astype(str)
    r["lane_phase_roams"] = [sum(1 for t in s.split(";") if t and float(t) < 480) for s in times]
    r["net_roam_kills"] = r["roam_kills"] - r["roam_deaths"]
    return r


def support_profile(rg, player_id):
    """One support's roam habits, with the league value and the player's percentile among
    supports with 20+ games (100 = roams the most / earliest / gets the most kills)."""
    p = rg[rg["player_id"] == player_id]
    if p.empty:
        return None
    per_player = rg.groupby("player_id").agg(
        n=("roams", "size"), roams=("roams", "mean"), first=("first_roam_secs", "median"),
        lane=("lane_phase_roams", "mean"), kills=("roam_kills", "mean"), deaths=("roam_deaths", "mean"))
    per_player = per_player[per_player["n"] >= 20]

    def pctl(col, value, higher_is_more=True):
        if per_player.empty or pd.isna(value):
            return None
        share = (per_player[col] < value).mean() if higher_is_more else (per_player[col] > value).mean()
        return round(share * 100)

    stats = {
        "games": len(p),
        "roams": p["roams"].mean(), "first": p["first_roam_secs"].median(),
        "lane": p["lane_phase_roams"].mean(), "kills": p["roam_kills"].mean(),
        "deaths": p["roam_deaths"].mean(),
        "with_jungler": p["with_jungler"].sum() / max(p["roams"].sum(), 1),
        "top_side": p["top_side_roams"].sum() / max(p["roams"].sum(), 1),
        "win_net_positive": p.loc[p["net_roam_kills"] > 0, "won"].mean(),
        "win_net_negative": p.loc[p["net_roam_kills"] < 0, "won"].mean(),
    }
    league = {"roams": rg["roams"].mean(), "first": rg["first_roam_secs"].median(),
              "lane": rg["lane_phase_roams"].mean(), "kills": rg["roam_kills"].mean(),
              "deaths": rg["roam_deaths"].mean()}
    ranks = {"roams": pctl("roams", stats["roams"]), "first": pctl("first", stats["first"], False),
             "lane": pctl("lane", stats["lane"]), "kills": pctl("kills", stats["kills"])}
    return stats, league, ranks


def roam_minutes(rg, player_id):
    """Roam starts per game by minute (3-13) for one support and for the league."""
    def per_minute(r):
        mins = [int(float(t)) // 60 for s in r["roam_times"].fillna("").astype(str) for t in s.split(";") if t]
        counts = pd.Series(mins, dtype=float).value_counts().reindex(range(3, 14), fill_value=0)
        return counts / max(len(r), 1)
    out = pd.DataFrame({"This support": per_minute(rg[rg["player_id"] == player_id]),
                        "League avg": per_minute(rg)})
    out.index = [f"{m}:00" for m in out.index]
    return out.round(2)


def roam_outcomes(rg):
    """League-wide: win rate by the support's net roam kills (kills minus deaths while roaming)
    and by whether the first roam came before 6:00."""
    buckets = pd.cut(rg["net_roam_kills"], [-99, -1, 0, 1, 99], labels=["−1 or worse", "0", "+1", "+2 or better"])
    by_net = rg.groupby(buckets, observed=True)["won"].agg(["mean", "size"])
    early = rg["first_roam_secs"] < 360
    return {
        "by_net": pd.DataFrame({"Win %": (by_net["mean"] * 100).round(0), "Games": by_net["size"]}),
        "early_win": rg.loc[early, "won"].mean(), "late_win": rg.loc[~early, "won"].mean(),
        "early_n": int(early.sum()), "late_n": int((~early).sum()),
    }


# ---------------------------------------------------------------- draft vs lanes

ROLES = ["top", "jungle", "mid", "bot", "support"]


def counter_pick_value(picks, lane_gold):
    """Per role: what picking your laner after the enemy's laner (counter-picking) is worth -
    the lane's net-worth difference at 14:00 and the win-rate edge. Blue side wins more on its
    own, so each number is half the gap between 'blue picked later' and 'red picked later'
    games, which cancels the side advantage."""
    p = picks[picks["role"].isin(ROLES)][KEYS + ["role", "side", "seq", "won"]].copy()
    p["won"] = p["won"].astype(float)
    m = p.merge(lane_gold[KEYS + ["role", "nw14"]], on=KEYS + ["role"])
    w = m.pivot_table(index=["series_id", "game", "role"], columns="side",
                      values=["seq", "nw14", "won"], aggfunc="first").dropna()
    if w.empty:
        return pd.DataFrame()
    blue_later = w[("seq", "blue")] > w[("seq", "red")]
    diff = w[("nw14", "blue")] - w[("nw14", "red")]
    blue_won = w[("won", "blue")]
    role_of = w.index.get_level_values("role")
    rows = []
    for role in ROLES:
        r = role_of == role
        a, b = diff[r & blue_later], diff[r & ~blue_later]
        if len(a) < 10 or len(b) < 10:
            continue
        rows.append({
            "Role": role.title(), "Games": int(r.sum()),
            "Lane gold at 14:00": round((a.mean() - b.mean()) / 2),
            "± (1 s.e.)": round(np.sqrt(a.var() / len(a) + b.var() / len(b)) / 2),
            "Win rate edge (pts)": round((blue_won[r & blue_later].mean() - blue_won[r & ~blue_later].mean()) / 2 * 100, 1),
        })
    return pd.DataFrame(rows)


def roam_by_champion(rg, picks, min_games=10):
    """Support champions: games, median first roam, roams and roam kills per game (no lane swaps)."""
    champ = picks[picks["role"] == "support"].drop_duplicates(KEYS)[KEYS + ["champion"]]
    r = rg.merge(champ, on=KEYS)
    out = r.groupby("champion").agg(games=("roams", "size"), first=("first_roam_secs", "median"),
                                    roams=("roams", "mean"), kills=("roam_kills", "mean"))
    return out[out["games"] >= min_games].sort_values("first")
