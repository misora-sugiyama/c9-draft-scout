"""
Next-pick prediction: which champion will a team pick next, given the draft so far?

For the picking team's next pick the model combines
  1. role: which role this team usually locks at this pick number (its own history blended
     with the league's), limited to the roles it still needs;
  2. meta: for each of those roles, how often each champion was picked in that role in the
     last 30 days, plus how often it was picked or banned at all (its presence);
  3. comfort: a boost for every recent game the team's player in that role has on the champion
     (older games count less: half-life 120 days).
  P(champion) = sum over open roles of P(role) x meta(champion, role) x (1 + comfort x games)
Champions that are banned, already picked, or locked by Fearless Draft are left out.

backtest() replays every game in date order and predicts each real pick from earlier games
only; build_predictor.py runs it, picks the weights and saves the accuracy for the app.
"""
import itertools
import math
from collections import defaultdict, deque

import numpy as np
import pandas as pd

ROLES = ["top", "jungle", "mid", "bot", "support"]
HALF_LIFE_DAYS = 120
META_DAYS = 30
SLOT_PRIOR = 5     # league games blended into a team's role-at-pick-number history
BASE = 0.3         # small floor so rarely played champions keep some chance
DEFAULT_WEIGHTS = {"comfort": 1.0, "presence": 1.0, "team": 0.0}
DECAY = math.log(2) / HALF_LIFE_DAYS


class PickModel:
    """Counts from past games; advance() moves the clock, update() adds a game, distribution() predicts."""

    def __init__(self, champions):
        self.champions = list(champions)
        self.index = {c: i for i, c in enumerate(self.champions)}
        n = len(self.champions)
        self.player = defaultdict(lambda: np.zeros(n))   # (player_id, role) -> decayed games
        self.team = defaultdict(lambda: np.zeros(n))     # (team_id, role) -> decayed games
        self.team_bans = defaultdict(lambda: np.zeros(n))  # team_id -> decayed bans
        self.slot_team = defaultdict(lambda: np.zeros(len(ROLES)))  # (team_id, pick no) -> roles
        self.slot_league = np.zeros((6, len(ROLES)))
        self.eligible = np.zeros((len(ROLES), n), dtype=bool)        # champion ever played in role
        self.meta = np.zeros((len(ROLES), n))                         # picks in role, last 30 days
        self.bans = np.zeros(n)                                       # bans, last 30 days
        self.events = deque()                                         # (day, role or None, champion)
        self.games = deque()                                          # day of each game, last 30 days
        self.day = 0.0

    # ------------------------------------------------ learning
    def advance(self, day):
        """Move the clock to `day` (days since the first game) and forget meta older than META_DAYS."""
        self.day = max(self.day, day)
        while self.events and self.events[0][0] < self.day - META_DAYS:
            _, r, c = self.events.popleft()
            if r is None:
                self.bans[c] -= 1
            else:
                self.meta[r, c] -= 1
        while self.games and self.games[0] < self.day - META_DAYS:
            self.games.popleft()

    def update(self, rows):
        """rows: one game's picks and bans (action, team_id, player_id, role, champion, team_pick_no)."""
        w = math.exp(DECAY * self.day)   # newer games weigh more; scaled back in distribution()
        self.games.append(self.day)
        for p in rows:
            c = self.index.get(p["champion"])
            if c is None:
                continue
            if p["action"] == "ban":
                self.bans[c] += 1
                self.team_bans[p["team_id"]][c] += w
                self.events.append((self.day, None, c))
                continue
            if p["role"] not in ROLES:
                continue
            r = ROLES.index(p["role"])
            self.player[(p["player_id"], r)][c] += w
            self.team[(p["team_id"], r)][c] += w
            self.eligible[r, c] = True
            self.meta[r, c] += 1
            self.events.append((self.day, r, c))
            if not pd.isna(p["team_pick_no"]):
                k = int(p["team_pick_no"])
                self.slot_team[(p["team_id"], k)][r] += 1
                self.slot_league[k, r] += 1

    # ------------------------------------------------ predicting
    def role_probs(self, team_id, pick_no, open_roles):
        """P(this pick is each role): the team's history at this pick number + the league's."""
        league = self.slot_league[pick_no]
        q = self.slot_team[(team_id, pick_no)] + SLOT_PRIOR * league / max(league.sum(), 1)
        mask = np.array([r in open_roles for r in ROLES], dtype=float)
        q = (q + 0.01) * mask
        return q / q.sum()

    def parts(self, team_id, roster, open_roles, unavailable):
        """Per open role: (role index, eligible mask, meta score, player games, team games)."""
        avail = np.ones(len(self.champions), dtype=bool)
        for c in unavailable:
            if c in self.index:
                avail[self.index[c]] = False
        scale = math.exp(-DECAY * self.day)
        presence = self.meta.sum(axis=0) + self.bans
        out = []
        for role in open_roles:
            r = ROLES.index(role)
            elig = self.eligible[r] & avail
            if not elig.any():
                continue
            out.append((r, elig, self.meta[r], presence,
                        self.player[(roster.get(role), r)] * scale,
                        self.team[(team_id, r)] * scale))
        return out

    @staticmethod
    def score(q, parts, weights):
        total = 0
        for r, elig, meta, presence, player, team in parts:
            s = elig * (meta + 0.2 * weights["presence"] * presence + BASE) \
                * (1 + weights["comfort"] * (player + weights["team"] * team))
            total = total + q[r] * s / s.sum()
        return total / total.sum()

    def distribution(self, team_id, roster, pick_no, open_roles, unavailable, weights=None):
        """Probability of each champion being the team's next pick (pandas Series, highest first)."""
        parts = self.parts(team_id, roster, open_roles, unavailable)
        if not parts:
            return pd.Series(dtype=float)
        q = self.role_probs(team_id, pick_no, [ROLES[p[0]] for p in parts])
        p = self.score(q, parts, weights or DEFAULT_WEIGHTS)
        return pd.Series(p, index=self.champions).sort_values(ascending=False)

    def presence(self):
        """Share of games in the last 30 days where each champion was picked or banned."""
        return (self.meta.sum(axis=0) + self.bans) / max(len(self.games), 1)

    def main_role(self, champion):
        c = self.index[champion]
        return ROLES[int(np.argmax(self.meta[:, c] + self.eligible[:, c] * 0.01))]

    def explain(self, champion, team_id, roster):
        """Why a champion scores: its main role, recent presence and the player's recent games."""
        c = self.index[champion]
        r = int(np.argmax(self.meta[:, c] + self.eligible[:, c] * 0.01))
        scale = math.exp(-DECAY * self.day)
        return {"role": ROLES[r],
                "recent_picks": int(self.meta[:, c].sum()), "recent_bans": int(self.bans[c]),
                "player_games": round(float(self.player[(roster.get(ROLES[r]), r)][c] * scale), 1)}


def assign_roles(champions, model):
    """Guess the role of each champion a team has already picked (best one-to-one match)."""
    if not champions:
        return {}
    weights = np.array([[model.meta[r, model.index[c]] + 2 * model.eligible[r, model.index[c]] + 0.01
                         if c in model.index else 1.0 for r in range(len(ROLES))] for c in champions])
    weights = weights / weights.sum(axis=1, keepdims=True)
    best = max(itertools.permutations(range(len(ROLES)), len(champions)),
               key=lambda perm: sum(math.log(weights[i, r]) for i, r in enumerate(perm)))
    return {c: ROLES[r] for c, r in zip(champions, best)}


def build_model(drafts):
    """A PickModel that has seen every pick and ban in `drafts` (the app's current filter)."""
    model = PickModel(sorted(drafts["champion"].dropna().unique()))
    start = drafts["date"].min()
    for (day, _, _), g in drafts.sort_values(["date", "series_id", "game", "seq"]).groupby(
            ["date", "series_id", "game"], sort=False):
        model.advance((day - start).days)
        model.update(g.to_dict("records"))
    return model


def weight_grid():
    grid = [{"comfort": c, "presence": p, "team": t}
            for c in (0.25, 0.5, 1.0, 2.0) for p in (0.0, 0.5, 1.0) for t in (0.0, 0.5)]
    grid.append({"comfort": 0.0, "presence": 0.0, "team": 0.0})   # baseline: role + recent picks only
    return grid


def backtest(drafts, eval_from=0.4, test_from=0.7):
    """Replay all games in date order, predicting each pick from earlier games only. Games in the
    first 40% of the timeline are history only, the next 30% choose the weights (validation)
    and the last 30% measure accuracy (test)."""
    d = drafts.copy()
    d["date"] = pd.to_datetime(d["date"])
    d["seq"] = pd.to_numeric(d["seq"])
    d["team_pick_no"] = pd.to_numeric(d["team_pick_no"], errors="coerce")
    model = PickModel(sorted(d["champion"].dropna().unique()))
    grid = weight_grid()
    games = list(d.sort_values(["date", "series_id", "game", "seq"]).groupby(
        ["date", "series_id", "game"], sort=False))
    start = d["date"].min()
    first_eval, first_test = int(len(games) * eval_from), int(len(games) * test_from)
    results = {part: [[] for _ in grid] for part in ("validation", "test")}  # (rank, log p)
    slots = defaultdict(list)                     # slot -> pick indices in the test part
    fearless = defaultdict(set)                   # series -> champions picked in earlier games
    for gi, ((day, series_id, _), g) in enumerate(games):
        model.advance((day - start).days)
        rows = g.to_dict("records")
        if gi >= first_eval:
            part = "test" if gi >= first_test else "validation"
            unavailable = set(fearless[series_id])
            roster = defaultdict(dict)
            for r in rows:
                if r["action"] == "pick" and r["role"] in ROLES:
                    roster[r["team_id"]][r["role"]] = r["player_id"]
            taken = defaultdict(list)
            for r in rows:
                if r["action"] == "pick" and r["role"] in ROLES and r["champion"] in model.index \
                        and not pd.isna(r["team_pick_no"]):
                    open_roles = [x for x in ROLES if x not in taken[r["team_id"]]]
                    parts = model.parts(r["team_id"], roster[r["team_id"]], open_roles, unavailable)
                    if parts:
                        q = model.role_probs(r["team_id"], int(r["team_pick_no"]),
                                             [ROLES[p[0]] for p in parts])
                        c = model.index[r["champion"]]
                        if part == "test":
                            slots[r["slot"]].append(len(results["test"][0]))
                        for k, w in enumerate(grid):
                            p = model.score(q, parts, w)
                            results[part][k].append((int((p > p[c]).sum()) + 1, math.log(max(p[c], 1e-9))))
                    taken[r["team_id"]].append(r["role"])
                if not pd.isna(r["champion"]):
                    unavailable.add(r["champion"])
        model.update(rows)
        fearless[series_id].update(r["champion"] for r in rows if r["action"] == "pick")

    def summary(part, k):
        res = np.array(results[part][k])
        ranks = res[:, 0]
        return {"picks": len(res), "top1": float((ranks <= 1).mean()), "top3": float((ranks <= 3).mean()),
                "top5": float((ranks <= 5).mean()), "top10": float((ranks <= 10).mean()),
                "logloss": float(-res[:, 1].mean())}

    best = min(range(len(grid) - 1), key=lambda k: summary("validation", k)["logloss"])
    test_ranks = np.array(results["test"][best])[:, 0]
    return {
        "weights": grid[best],
        "validation": summary("validation", best),
        "test": summary("test", best),
        "test_baseline": summary("test", len(grid) - 1),
        "test_top5_by_slot": {s: float((test_ranks[idx] <= 5).mean()) for s, idx in sorted(slots.items())},
        "test_period": [str(games[first_test][0][0].date()), str(games[-1][0][0].date())],
    }
