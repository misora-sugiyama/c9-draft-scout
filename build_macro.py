"""
Macro scouting tables from GRID event data: objectives, jungle routes and support roams.

GRID puts every player's position in each event's seriesState (about one snapshot every
3-4 seconds), and every kill, tower and epic monster as its own event. This script reads
each series once and writes four tables (derived data - never commit):

  objectives.csv    one row per kill (first 15 min), tower, dragon, void grub, herald,
                    Atakhan, baron and scuttle crab, with game time and team
  jungle.csv        one row per jungler per game: start camp, side of the map at 3:15,
                    first gank (time and lane)
  jungle_paths.csv  each jungler's position every 3 s from 1:30 to 4:00 (for the map)
  roams.csv         one row per support per game: roams away from bot side, 3:00-14:00
  lane_gold.csv     each player's net worth at 10:00 and 14:00 (to test counter-picking)

Run:  python build_macro.py   (after build_drafts.py, which works out each player's role)
"""
import csv
import json
import math
import time
from collections import Counter, defaultdict
from pathlib import Path

from build_drafts import DATA, PROCESSED, final_series_state, zstd
from build_laneswaps import game_rosters, load_roles
from rift import half, in_base, lane_of, nearest_camp

OUT_DIR = PROCESSED
TRACK_END = 900          # keep positions and kills for the first 15 minutes
START_WINDOW = (92, 112)  # where the jungler stands just after camps spawn (1:30)
GANK_WINDOW = (135, 600)  # first gank: 2:15 to 10:00
GANK_RANGE = 2500         # an enemy laner this close, in the same lane, makes it a gank
GANK_MARGIN = 600         # the jungler may stand this far outside the lane corridor
GANK_MIN_SECS = 6         # ...for at least this long (walking across mid takes ~4 s)
ROAM_WINDOW = (180, 840)  # support roams: 3:00 to 14:00
ROAM_EDGE = -1500         # support counts as roaming once y - x is above this (left the bot side)
ROAM_REACH = -300         # ...and the roam reaches at least the mid lane (y - x above this)
PATH_TIMES = list(range(90, 241, 3))   # positions arrive every 3-4 s, so the map follows the real route

OBJECTIVES = {"VoidGrub": "grub", "RiftHerald": "herald", "Baron": "baron",
              "ElderDragon": "elder", "RiftScuttlerTop": "scuttle", "RiftScuttlerBot": "scuttle"}

COLUMNS = {
    "objectives": ["series_id", "game", "secs", "team_id", "kind", "detail",
                   "player_id", "assists", "x", "y"],
    "jungle": ["series_id", "game", "team_id", "side", "player_id", "start_camp",
               "start_owner", "start_half", "half_315", "first_gank_secs", "first_gank_lane"],
    "jungle_paths": ["series_id", "game", "team_id", "player_id", "t", "x", "y"],
    "roams": ["series_id", "game", "team_id", "side", "player_id", "roams", "first_roam_secs",
              "mid_roams", "top_side_roams", "with_jungler", "roam_kills", "roam_deaths",
              "roam_times"],
    "lane_gold": ["series_id", "game", "team_id", "player_id", "role", "nw10", "nw14"],
}


def objective_kind(etype):
    """'player-completed-slayMountainDrake' -> ('dragon', 'Mountain'), etc."""
    name = etype.split("completed-slay", 1)[1]
    if name.endswith("Drake"):
        return "dragon", name[:-5]
    if name.endswith("Atakhan"):
        return "atakhan", name[:-7]
    if name in OBJECTIVES:
        kind = OBJECTIVES[name]
        return kind, ("top" if name.endswith("Top") else "bot") if kind == "scuttle" else ""
    return None, None


def read_series(path, rosters):
    """Positions (game_id -> player_id -> {secs: (x, y)}), net worth at 10:00 and 14:00
    (game_id -> player_id -> {"nw10", "nw14"}) and event rows for one series."""
    positions = {gid: defaultdict(dict) for gid in rosters}
    gold = {gid: defaultdict(dict) for gid in rosters}
    events = []
    late = False  # past TRACK_END in the current game: only objective lines are still needed
    with zstd.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            wanted = "completed-slay" in line or "destroyed-tower" in line
            if late:
                if '"series-started-game"' in line:
                    late = False
                elif not wanted:
                    continue
            elif not (wanted or '"position"' in line):
                continue
            for ev in json.loads(line).get("events", []):
                games = (ev.get("seriesState") or {}).get("games") or []
                if not games:
                    continue
                g = games[-1]
                gid = g.get("id")
                secs = (g.get("clock") or {}).get("currentSeconds")
                if gid not in rosters or secs is None:
                    continue
                if secs > TRACK_END:
                    late = True
                events.extend(event_rows(ev, gid, secs))
                if secs <= TRACK_END:
                    for t in g.get("teams") or []:
                        for p in t.get("players") or []:
                            if p.get("id") not in rosters[gid]["players"]:
                                continue
                            pos = p.get("position")
                            if pos:
                                positions[gid][p["id"]][secs] = (pos["x"], pos["y"])
                            worth = p.get("netWorth")
                            if worth is not None:
                                if secs <= 600:
                                    gold[gid][p["id"]]["nw10"] = worth
                                if secs <= 840:
                                    gold[gid][p["id"]]["nw14"] = worth
    return positions, events, gold


def event_rows(ev, gid, secs):
    etype = ev.get("type", "")
    actor = ev.get("actor") or {}
    team = actor.get("id") if actor.get("type") == "team" else (actor.get("state") or {}).get("teamId")
    row = {"gid": gid, "secs": secs, "team_id": team, "player_id": actor.get("id") if actor.get("type") == "player" else "",
           "detail": "", "assists": "", "x": "", "y": ""}
    if etype == "player-killed-player" and secs <= TRACK_END:
        target = ev.get("target") or {}
        delta = (actor.get("stateDelta") or {}).get("game") or {}
        pos = ((target.get("state") or {}).get("game") or {}).get("position") or {}
        row.update(kind="kill", detail=target.get("id", ""),
                   assists=";".join(a["playerId"] for a in delta.get("killAssistsReceivedFromPlayer", [])),
                   x=pos.get("x", ""), y=pos.get("y", ""))
        return [row]
    if etype.endswith("destroyed-tower"):
        tower = (ev.get("target") or {}).get("id", "")       # e.g. red-turret-top-1
        row.update(kind="tower", detail=tower.replace("-turret-", " "))
        return [row]
    if "completed-slay" in etype:
        kind, detail = objective_kind(etype)
        if kind:
            row.update(kind=kind, detail=detail)
            return [row]
    return []


def nearest(track, t, tol):
    """Position closest in time to t (within tol seconds), or None."""
    best, best_dt = None, tol + 1
    for s, xy in track.items():
        if abs(s - t) < best_dt:
            best, best_dt = xy, abs(s - t)
    return best


def jungle_row(track, enemies, own_side, kills, pid):
    """Start camp, side at 3:15 and first gank for one jungler.
    enemies: the enemy laners' tracks. The first gank is the earlier of (a) 6+ s next to an
    enemy laner inside that lane and (b) a kill in a lane that the jungler killed, assisted or died in."""
    times = sorted(track)
    start = [track[s] for s in times if START_WINDOW[0] <= s <= START_WINDOW[1]]
    camp = owner = start_half = ""
    if start:
        sx = sorted(p[0] for p in start)[len(start) // 2]
        sy = sorted(p[1] for p in start)[len(start) // 2]
        owner, camp = nearest_camp(sx, sy)
        owner = "own" if owner == own_side else ("enemy" if owner else "")
        camp = camp or "other"
        start_half = half(sx, sy)
    p315 = nearest(track, 195, 10)

    def gank_lane(s):
        x, y = track[s]
        lane = lane_of(x, y, GANK_MARGIN)
        if not lane or nearest_camp(x, y, 900)[1]:   # clearing a camp next to the lane is not a gank
            return None
        for e in enemies:
            if s in e:
                ex, ey = e[s]
                if lane_of(ex, ey, GANK_MARGIN) == lane and math.hypot(ex - x, ey - y) < GANK_RANGE:
                    return lane
        return None

    gank_secs = gank = ""
    run_lane, run_start = None, None
    for s in (s for s in times if GANK_WINDOW[0] <= s <= GANK_WINDOW[1]):
        lane = gank_lane(s)
        if lane != run_lane:
            run_lane, run_start = lane, s
        elif lane and s - run_start >= GANK_MIN_SECS:
            gank_secs, gank = run_start, lane
            break
    for k in kills:
        if not (GANK_WINDOW[0] <= k["secs"] <= GANK_WINDOW[1]) or k["x"] == "":
            continue
        if pid not in (k["player_id"], k["detail"]) and pid not in k["assists"].split(";"):
            continue
        lane = lane_of(float(k["x"]), float(k["y"]), GANK_MARGIN)
        if not lane:
            continue
        if gank_secs == "" or k["secs"] < gank_secs:
            gank_secs, gank = k["secs"], lane
        break  # kills are in time order: only the first lane kill the jungler was in matters
    return {"start_camp": camp, "start_owner": owner, "start_half": start_half,
            "half_315": half(*p315) if p315 else "",
            "first_gank_secs": gank_secs, "first_gank_lane": gank}


def roam_row(track, jungler, kills, pid):
    """Roams for one support: runs of 2+ snapshots away from the bot side (not in base)."""
    times = [s for s in sorted(track) if ROAM_WINDOW[0] <= s <= ROAM_WINDOW[1]]
    runs, run = [], []
    for s in times:
        x, y = track[s]
        if not in_base(x, y) and y - x > ROAM_EDGE:
            run.append(s)
        else:
            if len(run) >= 2:
                runs.append(run)
            run = []
    if len(run) >= 2:
        runs.append(run)
    runs = [r for r in runs if max(track[s][1] - track[s][0] for s in r) > ROAM_REACH]
    mid = top = with_jg = 0
    for r in runs:
        if max(track[s][1] - track[s][0] for s in r) > 3000:
            top += 1
        else:
            mid += 1
        if any(s in jungler and math.hypot(jungler[s][0] - track[s][0], jungler[s][1] - track[s][1]) < 2000
               for s in r):
            with_jg += 1
    roam_kills = roam_deaths = 0
    for k in kills:
        if not (ROAM_WINDOW[0] <= k["secs"] <= ROAM_WINDOW[1]) or k["x"] == "":
            continue
        x, y = float(k["x"]), float(k["y"])
        if in_base(x, y) or y - x <= ROAM_EDGE:
            continue
        if k["player_id"] == pid or pid in k["assists"].split(";"):
            roam_kills += 1
        elif k["detail"] == pid:
            roam_deaths += 1
    return {"roams": len(runs), "first_roam_secs": runs[0][0] if runs else "",
            "mid_roams": mid, "top_side_roams": top, "with_jungler": with_jg,
            "roam_kills": roam_kills, "roam_deaths": roam_deaths,
            "roam_times": ";".join(str(r[0]) for r in runs)}


def series_rows(series_id, rosters, positions, events, gold):
    out = {name: [] for name in COLUMNS}
    for e in events:
        info = rosters[e["gid"]]
        out["objectives"].append({"series_id": series_id, "game": info["no"],
                                  **{k: e[k] for k in COLUMNS["objectives"][2:]}})
    for gid, info in rosters.items():
        by_role = {}
        for pid, (team_id, role) in info["players"].items():
            by_role[(team_id, role)] = pid
        kills = [e for e in events if e["gid"] == gid and e["kind"] == "kill"]
        for pid, (team_id, role) in info["players"].items():
            g = gold[gid].get(pid, {})
            out["lane_gold"].append({"series_id": series_id, "game": info["no"], "team_id": team_id,
                                     "player_id": pid, "role": role,
                                     "nw10": g.get("nw10", ""), "nw14": g.get("nw14", "")})
        for team_id, side in info["sides"].items():
            base = {"series_id": series_id, "game": info["no"], "team_id": team_id}
            enemy_laners = [positions[gid].get(pid, {}) for pid, (t, role) in info["players"].items()
                            if t != team_id and role != "jungle"]
            jg = by_role.get((team_id, "jungle"))
            if jg and positions[gid].get(jg):
                track = positions[gid][jg]
                out["jungle"].append({**base, "side": side, "player_id": jg,
                                      **jungle_row(track, enemy_laners, side, kills, jg)})
                early = {s: xy for s, xy in track.items() if PATH_TIMES[0] - 8 <= s <= PATH_TIMES[-1] + 8}
                for t in PATH_TIMES:
                    p = nearest(early, t, 8)
                    if p:
                        out["jungle_paths"].append({**base, "player_id": jg, "t": t, "x": p[0], "y": p[1]})
            sup = by_role.get((team_id, "support"))
            if sup and positions[gid].get(sup):
                out["roams"].append({**base, "side": side, "player_id": sup,
                                     **roam_row(positions[gid][sup], positions[gid].get(jg, {}), kills, sup)})
    return out


def main():
    with open(DATA / "lol" / "series.csv", encoding="utf-8") as f:
        series_list = list(csv.DictReader(f))
    roles = load_roles()
    tables = {name: [] for name in COLUMNS}
    start = time.time()
    for i, series in enumerate(series_list, 1):
        path = DATA / series["file"]
        state = final_series_state(path)
        if state:
            rosters = game_rosters(series["series_id"], state, roles)
            positions, events, gold = read_series(path, rosters)
            for name, rows in series_rows(series["series_id"], rosters, positions, events, gold).items():
                tables[name].extend(rows)
        if i % 50 == 0:
            print(f"{i}/{len(series_list)} series ({time.time() - start:.0f}s)", flush=True)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        with open(OUT_DIR / f"{name}.csv", "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=COLUMNS[name])
            writer.writeheader()
            writer.writerows(rows)
        print(f"saved -> {OUT_DIR / (name + '.csv')}  ({len(rows)} rows)")

    print("\nobjective events:", dict(Counter(r["kind"] for r in tables["objectives"])))
    jg = tables["jungle"]
    print("jungle start camps:", dict(Counter((r["side"], r["start_camp"]) for r in jg).most_common(14)))
    ganked = [r for r in jg if r["first_gank_lane"]]
    print(f"first gank found in {len(ganked)}/{len(jg)} jungler-games:",
          dict(Counter(r["first_gank_lane"] for r in ganked)))
    sup = tables["roams"]
    print(f"support roams per game: {sum(r['roams'] for r in sup) / max(len(sup), 1):.2f}  "
          f"({len(sup)} support-games, {time.time() - start:.0f}s)")


if __name__ == "__main__":
    main()
