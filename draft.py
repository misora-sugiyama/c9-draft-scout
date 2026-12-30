"""
Draft room logic: the pro draft order, whose turn it is, and what to do with it.

- predictions for the opponent's turn (their next pick or ban), from predict.PickModel;
- pick-order advice for our turn: which champions to lock now because the opponent may take
  or ban them before our next pick, and which can wait;
- support rules from a support main (the author): lock the support early when supports have
  little impact in the current meta, when one of the strongest supports is still open, or when
  the planned support is off-meta or role-limited (the comp should be built around it).
The data says counter-picking a lane is worth almost nothing in pro play (macro.counter_pick_value),
so the advice never saves a role just to counter it.
"""
import numpy as np
import pandas as pd

from predict import ROLES, assign_roles

NO_BAN = "(no ban)"
# Pro draft order: 6 bans, 6 picks (B1 R1 R2 B2 B3 R3), 4 bans, 4 picks (R4 B4 B5 R5).
# "blue" and "red" here mean the draft position (first pick / second pick). Until 2025 that was also
# the map side; under Riot's First Selection rule (2026) a team chooses either the side or the order.
ORDER = [("blue", "ban"), ("red", "ban"), ("blue", "ban"), ("red", "ban"), ("blue", "ban"), ("red", "ban"),
         ("blue", "pick"), ("red", "pick"), ("red", "pick"), ("blue", "pick"), ("blue", "pick"), ("red", "pick"),
         ("red", "ban"), ("blue", "ban"), ("red", "ban"), ("blue", "ban"),
         ("red", "pick"), ("blue", "pick"), ("blue", "pick"), ("red", "pick")]
LOW_IMPACT = 0.85     # supports get under 85% of their usual share of bans -> low-impact meta
OFF_META_SHARE = 0.03  # under 3% of recent support picks -> off-meta support
STRONG_SUPPORTS = 3    # the 3 supports with the highest recent presence count as strongest


def _labels():
    labels, n = [], {("blue", "ban"): 0, ("red", "ban"): 0, ("blue", "pick"): 0, ("red", "pick"): 0}
    for side, action in ORDER:
        n[(side, action)] += 1
        k = n[(side, action)]
        labels.append(f"{side[0].upper()}{k}" if action == "pick" else f"{side[0].upper()} ban {k}")
    return labels


LABELS = _labels()


def other(side):
    return "red" if side == "blue" else "blue"


class DraftState:
    """The draft so far, entered as one list of champions in draft order (bans included)."""

    def __init__(self, sequence, our_side):
        self.sequence = list(sequence)[:len(ORDER)]
        self.our, self.their = our_side, other(our_side)
        self.picks = {"blue": [], "red": []}
        self.bans = {"blue": [], "red": []}
        for (side, action), champ in zip(ORDER, self.sequence):
            (self.picks if action == "pick" else self.bans)[side].append(champ)
        self.step = len(self.sequence)
        self.done = self.step >= len(ORDER)
        self.next_side, self.next_action = (None, None) if self.done else ORDER[self.step]

    def unavailable(self, fearless=()):
        return {c for c in self.sequence if c != NO_BAN} | set(fearless)

    def window_after_now(self, side):
        """Opponent picks and bans between `side`'s current pick and its next pick.
        None when this is `side`'s last pick.
        This method is called on our turn, before our pick is entered."""
        picks = bans = 0
        for s, a in ORDER[self.step + 1:]:
            if s == side and a == "pick":
                return picks, bans
            if s != side:
                picks += a == "pick"
                bans += a == "ban"
        return None

    def window_until_last(self, side):
        """Opponent picks and bans between now and `side`'s last pick (if the role is left to the end).
        This method is called on our turn, before our pick is entered."""
        last = max(i for i, (s, a) in enumerate(ORDER) if s == side and a == "pick")
        rest = ORDER[self.step + 1:last]
        return (sum(s != side and a == "pick" for s, a in rest), sum(s != side and a == "ban" for s, a in rest))

    def board(self):
        """Rows for the board: slot label, side, action, champion (or '')."""
        return [{"slot": lab, "side": s, "action": a,
                 "champion": self.sequence[i] if i < self.step else "",
                 "next": i == self.step}
                for i, (lab, (s, a)) in enumerate(zip(LABELS, ORDER))]


def open_roles(picks, model):
    taken = assign_roles(picks, model)
    return [r for r in ROLES if r not in taken.values()], taken


def likely_role(model, champion, roles):
    c = model.index[champion]
    scores = [(model.meta[ROLES.index(r), c] + 5 * model.eligible[ROLES.index(r), c], r) for r in roles]
    return max(scores)[1] if scores else model.main_role(champion)


def is_flex(model, champion):
    """Played in 2+ roles, each with 15%+ of its picks in the last 30 days (or all time)."""
    c = model.index[champion]
    counts = model.meta[:, c] if model.meta[:, c].sum() >= 5 else model.eligible[:, c].astype(float)
    total = counts.sum()
    return total > 0 and (counts / total >= 0.15).sum() >= 2


# ---------------------------------------------------------------- support rules

def support_context(drafts, model, champions):
    """What the support rules need: is this a low-impact support meta, which supports are the
    strongest right now, and which are off-meta or role-limited."""
    picks = drafts[(drafts["action"] == "pick") & drafts["role"].isin(ROLES)]
    main = picks.groupby("champion")["role"].agg(lambda s: s.value_counts().idxmax())
    bans = drafts[drafts["action"] == "ban"]["champion"]
    usual = bans.map(main).eq("support").mean()
    recent_bans = pd.Series(model.bans, index=model.champions)
    recent = recent_bans[[c for c in recent_bans.index if main.get(c) == "support"]].sum() / max(recent_bans.sum(), 1)
    sup = ROLES.index("support")
    sup_picks = pd.Series(model.meta[sup], index=model.champions)
    supports = [c for c in model.champions if main.get(c) == "support" or model.meta[sup, model.index[c]] > 0]
    presence = pd.Series(model.presence(), index=model.champions)[supports].sort_values(ascending=False)
    share = sup_picks / max(sup_picks.sum(), 1)
    role_limited = set()
    if champions is not None:
        info = champions.set_index("champion")
        for c in supports:
            if c in info.index:
                cls, tags = str(info.at[c, "class"]), str(info.at[c, "tags"])
                if cls not in ("Support", "Tank") and "Support" not in tags:
                    role_limited.add(c)
    return {"recent_ban_share": recent, "usual_ban_share": usual,
            "low_impact": usual > 0 and recent < LOW_IMPACT * usual,
            "strongest": list(presence.head(STRONG_SUPPORTS).index),
            "off_meta": {c for c in supports if share.get(c, 0) < OFF_META_SHARE},
            "role_limited": role_limited}


def support_reasons(champion, ctx, deny, planned=False):
    """planned: our support has played this champion recently (the off-meta rule needs a plan)."""
    out = []
    if ctx["low_impact"]:
        out.append(f"Support rule: supports get only {ctx['recent_ban_share']:.0%} of recent bans "
                   f"(usually {ctx['usual_ban_share']:.0%}), so locking support early gives little away")
    if champion in ctx["strongest"] and deny >= 0.1:
        out.append("Support rule: one of the strongest supports right now is still open, so secure it")
    if planned and (champion in ctx["role_limited"] or champion in ctx["off_meta"]):
        kind = "role-limited" if champion in ctx["role_limited"] else "off-meta"
        out.append(f"Support rule: {kind} support your support plays, so lock it early and build the comp around it")
    return out


# ---------------------------------------------------------------- recommendations

TEAM_BAN_WEIGHT = 0.3   # tested in ban_backtest(): top-1 12.9% -> 15.3%, top-5 47.6% -> 50.9%


def ban_odds(model, fit, banning_team=None):
    """Chance a team spends one ban on each champion: the league's recent ban rate, how much the
    other team wants it (fit) and, when known, the banning team's own ban habits."""
    rate = pd.Series(model.bans, index=model.champions)
    rate = rate / max(rate.sum(), 1)
    fit = fit.reindex(model.champions, fill_value=0)
    habits = model.team_bans.get(banning_team) if banning_team is not None else None
    if habits is None or habits.sum() == 0:
        return 0.5 * rate + 0.5 * fit
    habits = pd.Series(habits / habits.sum(), index=model.champions)
    half = (1 - TEAM_BAN_WEIGHT) / 2
    return half * rate + half * fit + TEAM_BAN_WEIGHT * habits


def pick_advice(model, weights, state, us, them, unavailable, support_ctx, top=6):
    """Our pick turn. us/them: dicts with team_id, roster (role -> player_id), names (role -> name).
    Returns (lock_now, can_wait, note)."""
    our_open, _ = open_roles(state.picks[state.our], model)
    their_open, _ = open_roles(state.picks[state.their], model)
    fit = model.distribution(us["team_id"], us["roster"], len(state.picks[state.our]) + 1,
                             our_open, unavailable, weights)
    opp = model.distribution(them["team_id"], them["roster"], len(state.picks[state.their]) + 1,
                             their_open, unavailable, weights).reindex(model.champions, fill_value=0)
    window = state.window_after_now(state.our)
    if window is None:
        return _rows(model, fit.head(top), None, us, support_ctx, our_open), pd.DataFrame(), \
            "This is your last pick: take the best fit. Nothing can be saved for later."
    opp_picks, opp_bans = window
    banned = ban_odds(model, fit, them["team_id"])
    deny = 1 - (1 - opp) ** opp_picks * (1 - banned) ** opp_bans
    cand = fit.head(20)
    rows = _rows(model, cand, deny, us, support_ctx, our_open)
    rows["Lock-now score"] = [f * (0.25 + d) * (1.5 if any(r.startswith("Support rule") for r in why) else 1)
                              for f, d, why in zip(rows["_fit"], rows["_deny"], rows["_why"])]
    lock = rows.sort_values("Lock-now score", ascending=False).head(5)
    wait = rows[(rows["_deny"] < 0.1) & ~rows["Champion"].isin(lock["Champion"])].head(5)
    note = (f"Before your next pick the opponent makes {opp_picks} pick(s) and {opp_bans} ban(s)."
            if opp_picks or opp_bans else "Your next pick comes straight after this one, so nothing is at risk in between.")
    return lock, wait, note


def _rows(model, fit, deny, us, support_ctx, our_open):
    rows = []
    for champ, p in fit.items():
        role = likely_role(model, champ, our_open)
        d = float(deny[champ]) if deny is not None else 0.0
        e = model.explain(champ, us["team_id"], us["roster"])
        player = us["names"].get(role, "–")
        why = []
        if d >= 0.2:
            why.append(f"may be gone before your next pick ({d:.0%})")
        games = float(model.player[(us["roster"].get(role), ROLES.index(role))][model.index[champ]]
                      * np.exp(-np.log(2) / 120 * model.day))
        if games >= 2:
            why.append(f"{player}: {games:.0f} recent games")
        if is_flex(model, champ):
            why.append("flex pick: hides your role assignment")
        if role == "support" and support_ctx:
            why = support_reasons(champ, support_ctx, d, planned=games >= 2) + why
        rows.append({"Champion": champ, "Role": role.title(), "Player": player,
                     "Fit %": round(p * 100, 1), "Taken or banned before your next pick": f"{d:.0%}" if deny is not None else "–",
                     "Recent presence": f"{model.presence()[model.index[champ]]:.0%}",
                     "Why": "; ".join(why) if why else "good fit for your open roles",
                     "_fit": p, "_deny": d, "_why": why})
    return pd.DataFrame(rows)


def their_pick(model, weights, state, them, unavailable, top=8):
    their_open, taken = open_roles(state.picks[state.their], model)
    dist = model.distribution(them["team_id"], them["roster"], len(state.picks[state.their]) + 1,
                              their_open, unavailable, weights)
    rows = []
    for champ, p in dist.head(top).items():
        role = likely_role(model, champ, their_open)
        e = model.explain(champ, them["team_id"], them["roster"])
        rows.append({"Champion": champ, "Chance %": round(p * 100, 1), "Role": role.title(),
                     "Their player": them["names"].get(role, "–"),
                     "Player's recent games": e["player_games"] if e["role"] == role else None,
                     "Recent presence": f"{model.presence()[model.index[champ]]:.0%}"})
    return pd.DataFrame(rows), their_open


def ban_advice(model, weights, state, them, unavailable, top=6):
    """Our ban turn: what they are most likely to pick next (their comfort is part of the model)."""
    their_open, _ = open_roles(state.picks[state.their], model)
    dist = model.distribution(them["team_id"], them["roster"], len(state.picks[state.their]) + 1,
                              their_open, unavailable, weights)
    rows = []
    for champ, p in dist.head(top).items():
        role = likely_role(model, champ, their_open)
        e = model.explain(champ, them["team_id"], them["roster"])
        why = [f"their likely next pick ({p:.0%})"]
        if e["role"] == role and e["player_games"] >= 2:
            why.append(f"{them['names'].get(role, '?')}: {e['player_games']:.0f} recent games")
        rows.append({"Champion": champ, "Role": role.title(), "Why": "; ".join(why)})
    return pd.DataFrame(rows)


def their_ban(model, weights, state, us, unavailable, top=6, them=None):
    """Their ban turn: champions they may ban (recent ban rates, what we would want, their habits)."""
    our_open, _ = open_roles(state.picks[state.our], model)
    fit = model.distribution(us["team_id"], us["roster"], len(state.picks[state.our]) + 1,
                             our_open, unavailable, weights)
    odds = ban_odds(model, fit, them["team_id"] if them else None)
    odds = odds[[c for c in odds.index if c not in unavailable]].sort_values(ascending=False)
    odds = odds / odds.sum()
    return pd.DataFrame({"Champion": odds.head(top).index, "Chance %": (odds.head(top).values * 100).round(1)})


def pocket_picks(picks, model, roster_names, roster_ids, unavailable, min_games=3, min_win=0.6, max_presence=0.1):
    """Off-meta pocket picks for our players: champions a player has 3+ games and a 60%+ win rate
    on, that the league rarely picks or bans now (under 10% of recent games)."""
    presence = pd.Series(model.presence(), index=model.champions)
    rows = []
    for role, pid in roster_ids.items():
        p = picks[(picks["player_id"] == pid)]
        g = p.groupby("champion").agg(games=("won", "size"), wins=("won", "sum"), last=("date", "max"))
        g = g[(g["games"] >= min_games) & (g["wins"] / g["games"] >= min_win)]
        for champ, r in g.iterrows():
            if champ in unavailable or presence.get(champ, 0) > max_presence:
                continue
            rows.append({"Player": roster_names.get(role, "–"), "Role": role.title(), "Champion": champ,
                         "Games": int(r["games"]), "Win %": round(r["wins"] / r["games"] * 100),
                         "League presence (30 days)": f"{presence.get(champ, 0):.0%}",
                         "Last played": r["last"].date()})
    out = pd.DataFrame(rows)
    return out.sort_values(["Win %", "Games"], ascending=False) if len(out) else out


def support_advice(model, weights, state, us, them, unavailable, ctx, top=4):
    """The support rules for our pick turn while our support is still open.
    Returns (list of reasons that fire for the whole meta, table of support options)."""
    our_open, _ = open_roles(state.picks[state.our], model)
    if "support" not in our_open or ctx is None:
        return [], pd.DataFrame()
    fit = model.distribution(us["team_id"], us["roster"], len(state.picks[state.our]) + 1,
                             ["support"], unavailable, weights)
    their_open, _ = open_roles(state.picks[state.their], model)
    opp = model.distribution(them["team_id"], them["roster"], len(state.picks[state.their]) + 1,
                             their_open, unavailable, weights).reindex(model.champions, fill_value=0)
    picks_left, bans_left = state.window_until_last(state.our)
    deny = 1 - (1 - opp) ** picks_left * (1 - ban_odds(model, fit, them["team_id"])) ** bans_left
    general = []
    if ctx["low_impact"]:
        general.append(f"Supports get only {ctx['recent_ban_share']:.0%} of recent bans (usually "
                       f"{ctx['usual_ban_share']:.0%}): support has less impact this meta, so lock it early "
                       "and keep the later picks for higher-impact roles.")
    candidates = list(fit.head(top).index) + [c for c in ctx["strongest"] if c not in unavailable]
    rows = []
    for champ in dict.fromkeys(candidates):
        why = []
        if champ in ctx["strongest"]:
            why.append(f"one of the {STRONG_SUPPORTS} strongest supports right now and still open: "
                       f"{deny[champ]:.0%} chance it is picked or banned if you leave support to your last pick")
        e = model.explain(champ, us["team_id"], us["roster"])
        played = e["player_games"] if e["role"] == "support" else 0
        if played >= 2 and (champ in ctx["role_limited"] or champ in ctx["off_meta"]):
            kind = "role-limited" if champ in ctx["role_limited"] else "off-meta"
            why.append(f"{kind} pick your support plays: lock it early and build the comp around it")
        rows.append({"Champion": champ, "Fit %": round(fit.get(champ, 0) * 100, 1),
                     f"{us['names'].get('support', 'Support')}'s recent games":
                         e["player_games"] if e["role"] == "support" else None,
                     "Why": "; ".join(why) if why else "best fit for your support"})
    return general, pd.DataFrame(rows)


def ban_backtest(drafts, weights, eval_from=0.7):
    """Replay games in date order and rank every real ban in the last 30% of the timeline with
    ban_odds() (league rate + other team's fit + the banning team's habits), using earlier games only.
    Also scores the same without team habits, for comparison."""
    import math
    from collections import defaultdict
    from predict import DECAY, PickModel
    d = drafts.copy()
    d["date"] = pd.to_datetime(d["date"])
    d["seq"] = pd.to_numeric(d["seq"])
    d["team_pick_no"] = pd.to_numeric(d["team_pick_no"], errors="coerce")
    model = PickModel(sorted(d["champion"].dropna().unique()))
    games = list(d.sort_values(["date", "series_id", "game", "seq"]).groupby(["date", "series_id", "game"], sort=False))
    start, first_eval = d["date"].min(), int(len(games) * eval_from)
    ranks = {"with_habits": [], "without": []}
    fearless = defaultdict(set)
    for gi, ((day, series_id, _), g) in enumerate(games):
        model.advance((day - start).days)
        rows = g.to_dict("records")
        if gi >= first_eval:
            unavailable = set(fearless[series_id])
            roster, taken = defaultdict(dict), defaultdict(list)
            for r in rows:
                if r["action"] == "pick" and r["role"] in ROLES:
                    roster[r["team_id"]][r["role"]] = r["player_id"]
            teams = list(dict.fromkeys(r["team_id"] for r in rows))
            for r in rows:
                if r["action"] == "ban" and r["champion"] in model.index and len(teams) == 2:
                    other_team = teams[1] if r["team_id"] == teams[0] else teams[0]
                    open_r = [x for x in ROLES if x not in taken[other_team]]
                    fit = model.distribution(other_team, roster[other_team], len(taken[other_team]) + 1,
                                             open_r, unavailable, weights)
                    for key, team in (("with_habits", r["team_id"]), ("without", None)):
                        odds = ban_odds(model, fit, team)
                        odds = odds[[c for c in odds.index if c not in unavailable]]
                        ranks[key].append(int((odds > odds[r["champion"]]).sum()) + 1)
                if r["action"] == "pick" and r["role"] in ROLES:
                    taken[r["team_id"]].append(r["role"])
                if isinstance(r["champion"], str):
                    unavailable.add(r["champion"])
        model.update(rows)
        fearless[series_id].update(r["champion"] for r in rows if r["action"] == "pick")

    def summary(v):
        v = np.array(v)
        return {"bans": int(len(v)), "top1": float((v <= 1).mean()), "top5": float((v <= 5).mean()),
                "top10": float((v <= 10).mean())}
    return {"with_habits": summary(ranks["with_habits"]), "without": summary(ranks["without"])}


# ---------------------------------------------------------------- First Selection (2026)

FIRST_SELECTION_START = "2026-01-01"


def first_selection(drafts, since=FIRST_SELECTION_START):
    """Under Riot's First Selection rule a team chooses the side or the draft order. For the games
    since `since`: one row per team per game with its side, whether it picked first, and the result."""
    d = drafts[drafts["date"] >= pd.Timestamp(since)]
    if d.empty:
        return None
    seq = pd.to_numeric(d["seq"])
    first = (d[seq == seq.groupby([d["series_id"], d["game"]]).transform("min")]
             [["series_id", "game", "team_id"]].rename(columns={"team_id": "first_team"}))
    tg = (d.drop_duplicates(["series_id", "game", "team_id"])
          [["series_id", "game", "team_id", "team", "side", "won", "league"]]
          .merge(first, on=["series_id", "game"]))
    tg["first_pick"] = tg["team_id"] == tg["first_team"]
    return tg


def _rate(x):
    n = len(x)
    p = x.mean() if n else float("nan")
    return p, n, (np.sqrt(p * (1 - p) / n) if n else float("nan"))


def first_selection_advice(tg):
    """(sentence, league table): which choice has won more, with its uncertainty."""
    rows = []
    for league, x in [("All", tg)] + list(tg.groupby("league")):
        blue, n_games, se = _rate(x.loc[x["side"] == "blue", "won"])
        first, _, _ = _rate(x.loc[x["first_pick"], "won"])
        rows.append({"League": league, "Games": n_games, "Blue side wins %": round(blue * 100, 1),
                     "First pick team wins %": round(first * 100, 1), "± (1 s.e.)": round(se * 100, 1),
                     "Red side picked first": int((x["first_pick"] & (x["side"] == "red")).sum())})
    table = pd.DataFrame(rows)
    blue, n, se = _rate(tg.loc[tg["side"] == "blue", "won"])
    first, _, _ = _rate(tg.loc[tg["first_pick"], "won"])
    side_edge, order_edge = blue - 0.5, first - 0.5
    better = "the blue side" if side_edge > order_edge else "the first pick"
    gap = abs(side_edge - order_edge) * 100
    lead = (f"Since First Selection began, blue side has won **{blue:.0%}** of {n} games and the first-pick "
            f"team **{first:.0%}**. ")
    if gap > 2 * se * 100:
        advice = f"If you have First Selection, the data clearly favors taking **{better}** ({gap:.0f} pts)."
    elif gap > se * 100:
        advice = (f"If you have First Selection, the data leans toward taking **{better}**, but the {gap:.0f} pt "
                  "gap is within two standard errors.")
    else:
        advice = "The data shows no real difference between the two choices."
    return lead + advice, table


def team_side_record(tg, team_id):
    """A team's 2026 results by side and by draft order."""
    t = tg[tg["team_id"] == team_id]
    out = {}
    for label, mask in (("Blue side", t["side"] == "blue"), ("Red side", t["side"] == "red"),
                        ("First pick", t["first_pick"]), ("Second pick", ~t["first_pick"])):
        p, n, _ = _rate(t.loc[mask, "won"])
        out[label] = f"{p:.0%} of {n}" if n else "–"
    return out
