"""
Build one tidy table of every pick and ban from the GRID League of Legends event files.

Input : ~/c9-data/stl-hackathon-2026-grid-starter-main   (GRID starter repo - never commit)
Output: ~/c9-data/processed/drafts.csv                    (derived data - never commit)

Run:  python build_drafts.py
"""
import csv
import json
import math
import os
import time
from collections import Counter, defaultdict
from itertools import permutations
from pathlib import Path

try:
    from compression import zstd  # Python 3.14+
except ImportError:  # Python 3.13 or older: pip install zstandard
    import zstandard as zstd

# Where the GRID starter data is and where the built tables go. Override with environment variables:
#   C9_GRID=/path/to/stl-hackathon-2026-grid-starter-main   C9_DATA=/path/to/processed
DATA = Path(os.environ.get("C9_GRID", Path.home() / "c9-data" / "stl-hackathon-2026-grid-starter-main"))
PROCESSED = Path(os.environ.get("C9_DATA", Path.home() / "c9-data" / "processed"))
OUT = PROCESSED / "drafts.csv"

# Most teams' players are listed in this order, but not all of them (see infer_roles).
ROLES = ["top", "jungle", "mid", "bot", "support"]

# Pro draft order: sequence number -> pick slot (B = blue side, R = red side)
PICK_SLOTS = {7: "B1", 8: "R1", 9: "R2", 10: "B2", 11: "B3", 12: "R3",
              17: "R4", 18: "B4", 19: "B5", 20: "R5"}

COLUMNS = ["series_id", "league", "event", "stage", "date", "game", "patch",
           "seq", "phase", "slot", "team_pick_no", "action",
           "team_id", "team", "side", "opponent_id", "opponent", "won",
           "champion", "player_id", "player", "role", "listed_role"]


def load_patches():
    """(series_id, game_number) -> patch, from meta/games.csv."""
    patches = {}
    with open(DATA / "meta" / "games.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            patches[(r["series_id"], r["game_number"])] = r["patch"]
    return patches


def final_series_state(path):
    """Return the last seriesState in an event file (the state when the series ended)."""
    last_line = None
    with zstd.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if '"seriesState"' in line:
                last_line = line
    if last_line is None:
        return None
    state = None
    for ev in json.loads(last_line).get("events", []):
        if ev.get("seriesState"):
            state = ev["seriesState"]
    return state


def draft_rows(series, state, patches):
    """Turn one series' final state into one row per pick or ban."""
    rows = []
    league = series["event"].split(" - ")[0].strip()
    for gi, g in enumerate(state.get("games") or [], 1):
        game_no = str(g.get("sequenceNumber") or gi)
        teams = {t["id"]: t for t in g.get("teams") or []}

        # (team_id, champion) -> (player_id, player_name, role)
        who = {}
        for t in teams.values():
            for idx, pl in enumerate(t.get("players") or []):
                champ = (pl.get("character") or {}).get("name")
                if champ:
                    role = ROLES[idx] if idx < len(ROLES) else "?"
                    who[(t["id"], champ)] = (pl.get("id", ""), pl.get("name", ""), role)

        for a in g.get("draftActions") or []:
            tid = (a.get("drafter") or {}).get("id")
            champ = (a.get("draftable") or {}).get("name")
            seq = int(a.get("sequenceNumber", 0))
            team = teams.get(tid, {})
            opp = next((t for oid, t in teams.items() if oid != tid), {})
            is_pick = a.get("type") == "pick"
            slot = PICK_SLOTS.get(seq, "") if is_pick else ""
            player_id, player, role = who.get((tid, champ), ("", "", "")) if is_pick else ("", "", "")
            rows.append({
                "series_id": series["series_id"],
                "league": league,
                "event": series["event"],
                "stage": series["stage"],
                "date": series["scheduled_start"][:10],
                "game": game_no,
                "patch": patches.get((series["series_id"], game_no), ""),
                "seq": seq,
                "phase": 1 if seq <= 12 else 2,
                "slot": slot,
                "team_pick_no": int(slot[1]) if slot else "",
                "action": a.get("type"),
                "team_id": tid,
                "team": team.get("name", tid),
                "side": team.get("side", ""),
                "opponent_id": opp.get("id", ""),
                "opponent": opp.get("name", ""),
                "won": team.get("won", ""),
                "champion": champ,
                "player_id": player_id,
                "player": player,
                "role": role,
            })
    return rows


def role_probs(picks, key):
    """P(role | champion or player), with +1 smoothing so unseen roles are unlikely, not impossible."""
    counts = defaultdict(Counter)
    for r in picks:
        counts[r[key]][r["role"]] += 1
    return {k: {role: (c[role] + 1) / (sum(c.values()) + len(ROLES)) for role in ROLES}
            for k, c in counts.items()}


def infer_roles(rows, rounds=3):
    """
    GRID does not list every team's players in role order (Cloud9's order changes from
    series to series), so infer roles from the champions played instead:
      round 0: give each team-game the role split that best fits each champion's usual role
      later  : also use each player's usual role, re-estimated from the previous round
    Changes row["role"] for picks in place; the original order is kept in "listed_role".
    """
    picks = [r for r in rows if r["action"] == "pick" and r["player_id"] and r["role"] in ROLES]
    for r in picks:
        r["listed_role"] = r["role"]
    groups = defaultdict(list)
    for r in picks:
        groups[(r["series_id"], r["game"], r["team_id"])].append(r)
    groups = [g for g in groups.values() if len(g) == len(ROLES)]

    for rnd in range(rounds):
        champ_p = role_probs(picks, "champion")
        player_p = role_probs(picks, "player_id") if rnd > 0 else None
        for group in groups:
            def score(perm):
                total = 0.0
                for r, role in zip(group, perm):
                    total += math.log(champ_p[r["champion"]][role])
                    if player_p:
                        total += 2 * math.log(player_p[r["player_id"]][role])
                return total
            best = max(permutations(ROLES), key=score)
            for r, role in zip(group, best):
                r["role"] = role

    changed = sum(r["role"] != r["listed_role"] for r in picks)
    print(f"roles inferred for {len(groups)} team-games; {changed} of {len(picks)} picks "
          f"differ from GRID's listed order")


def write_csv(rows, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS, restval="")
        writer.writeheader()
        writer.writerows(rows)


def print_summary(rows):
    games = {(r["series_id"], r["game"]) for r in rows}
    picks = [r for r in rows if r["action"] == "pick"]
    print(f"games: {len(games)}  rows: {len(rows)}")
    print("picks per role:", dict(Counter(r["role"] or "(unmatched)" for r in picks)))
    sup = [r for r in picks if r["role"] == "support"]
    phase1 = sum(1 for r in sup if r["phase"] == 1)
    print(f"support locked in phase 1: {phase1 / len(sup) * 100:.1f}% of games")


def main():
    patches = load_patches()
    with open(DATA / "lol" / "series.csv", encoding="utf-8") as f:
        series_list = list(csv.DictReader(f))

    rows, skipped = [], 0
    start = time.time()
    for i, series in enumerate(series_list, 1):
        state = final_series_state(DATA / series["file"])
        if state:
            rows.extend(draft_rows(series, state, patches))
        else:
            skipped += 1
        if i % 100 == 0:
            print(f"{i}/{len(series_list)} series ({time.time() - start:.0f}s)")

    infer_roles(rows)
    write_csv(rows, OUT)
    print(f"\nsaved -> {OUT}  (skipped {skipped} series without state)")
    print_summary(rows)


if __name__ == "__main__":
    main()
