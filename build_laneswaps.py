"""
Detect early-game lane setups (standard vs lane swap) from GRID position data.

For every game, collect each player's position between 1:30 and 4:00 of game time.
Map: (0, 0) is the blue base (bottom-left). Top lane runs along the top-left edges,
bot lane along the bottom-right edges, so y - x tells which side lane a player is in.
A team "swaps" when its bot laner and support are seen in the top-lane zone more than in the
bot-lane zone (time spent in base, mid or the river does not count either way).

Output: ~/c9-data/processed/laneswaps.csv  (one row per team per game - never commit)

Run:  python build_laneswaps.py   (after build_drafts.py, which works out each player's role)
"""
import csv
import json
import time
from collections import Counter, defaultdict
from pathlib import Path

from build_drafts import DATA, OUT as DRAFTS, PROCESSED, ROLES, final_series_state, zstd

OUT = PROCESSED / "laneswaps.csv"
WINDOW = (90, 240)   # game-time seconds to look at (1:30 to 4:00)
LANE_EDGE = 3500     # |y - x| above this = in a side lane (only top, bot and support are judged)
MIN_SHARE = 0.3      # the duo must be seen in a side lane at least this often to get a label

COLUMNS = ["series_id", "game", "team_id", "side", "lane_setup",
           "duo_top_share", "duo_bot_share", "toplaner_bot_share", "samples"]


def zone(pos):
    d = pos["y"] - pos["x"]
    if d > LANE_EDGE:
        return "top"
    if d < -LANE_EDGE:
        return "bot"
    return "middle"


def load_roles():
    """(series_id, game, player_id) -> role, as inferred in drafts.csv (run build_drafts.py first)."""
    roles = {}
    with open(DRAFTS, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["action"] == "pick" and r["player_id"] and r["role"] in ROLES:
                roles[(r["series_id"], r["game"], r["player_id"])] = r["role"]
    return roles


def game_rosters(series_id, final_state, roles):
    """game_id -> game number, team sides, and player_id -> (team_id, role)."""
    rosters = {}
    for gi, g in enumerate(final_state.get("games") or [], 1):
        info = {"no": str(g.get("sequenceNumber") or gi), "sides": {}, "players": {}}
        for t in g.get("teams") or []:
            info["sides"][t["id"]] = t.get("side", "")
            for pl in t.get("players") or []:
                role = roles.get((series_id, info["no"], pl["id"]))
                if role:
                    info["players"][pl["id"]] = (t["id"], role)
        rosters[g.get("id")] = info
    return rosters


def early_zones(path, rosters):
    """game_id -> player_id -> list of zones seen inside WINDOW."""
    zones = {gid: defaultdict(list) for gid in rosters}
    done = set()
    skipping = False  # after a game passes WINDOW, skip lines until the next game starts
    with zstd.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if skipping:
                if '"series-started-game"' not in line:
                    continue
                skipping = False
            if '"position"' not in line:
                continue
            for ev in json.loads(line).get("events", []):
                for g in (ev.get("seriesState") or {}).get("games") or []:
                    gid = g.get("id")
                    if gid not in zones or gid in done:
                        continue
                    secs = (g.get("clock") or {}).get("currentSeconds")
                    if secs is None or secs < WINDOW[0]:
                        continue
                    if secs > WINDOW[1]:
                        done.add(gid)
                        skipping = True
                        continue
                    for t in g.get("teams") or []:
                        for pl in t.get("players") or []:
                            pos = pl.get("position")
                            if pos and pl.get("id") in rosters[gid]["players"]:
                                zones[gid][pl["id"]].append(zone(pos))
            if len(done) == len(zones):
                break
    return zones


def share(zone_list, target):
    return sum(z == target for z in zone_list) / len(zone_list) if zone_list else None


def classify(by_role):
    """by_role: role -> list of zones. Returns the setup label and the shares behind it."""
    duo = by_role.get("bot", []) + by_role.get("support", [])
    duo_top, duo_bot = share(duo, "top"), share(duo, "bot")
    top_bot = share(by_role.get("top", []), "bot")
    if duo_top is None:
        label = "unknown"
    elif duo_top >= MIN_SHARE and duo_top > duo_bot:
        label = "swap"
    elif duo_bot >= MIN_SHARE:
        label = "standard"
    else:
        label = "other"
    return label, duo_top, duo_bot, top_bot


def lane_rows(series_id, rosters, zones):
    rows = []
    for gid, info in rosters.items():
        by_team = defaultdict(lambda: defaultdict(list))
        for pid, zs in zones.get(gid, {}).items():
            team_id, role = info["players"][pid]
            by_team[team_id][role].extend(zs)
        for team_id, side in info["sides"].items():
            by_role = by_team.get(team_id, {})
            label, duo_top, duo_bot, top_bot = classify(by_role)
            rows.append({
                "series_id": series_id, "game": info["no"], "team_id": team_id, "side": side,
                "lane_setup": label,
                "duo_top_share": "" if duo_top is None else round(duo_top, 2),
                "duo_bot_share": "" if duo_bot is None else round(duo_bot, 2),
                "toplaner_bot_share": "" if top_bot is None else round(top_bot, 2),
                "samples": len(by_role.get("bot", [])),
            })
    return rows


def main():
    with open(DATA / "lol" / "series.csv", encoding="utf-8") as f:
        series_list = list(csv.DictReader(f))

    roles = load_roles()
    rows = []
    start = time.time()
    for i, series in enumerate(series_list, 1):
        path = DATA / series["file"]
        state = final_series_state(path)
        if state:
            rosters = game_rosters(series["series_id"], state, roles)
            rows.extend(lane_rows(series["series_id"], rosters, early_zones(path, rosters)))
        if i % 50 == 0:
            print(f"{i}/{len(series_list)} series ({time.time() - start:.0f}s)")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    labels = Counter(r["lane_setup"] for r in rows)
    print(f"\nsaved -> {OUT}  ({len(rows)} team-games, {time.time() - start:.0f}s)")
    print("lane setups:", dict(labels))
    for side in ("blue", "red"):
        s = [r for r in rows if r["side"] == side and r["lane_setup"] != "unknown"]
        if s:
            pct = sum(r["lane_setup"] == "swap" for r in s) / len(s) * 100
            print(f"{side} side swap rate: {pct:.1f}% of {len(s)} games")


if __name__ == "__main__":
    main()
