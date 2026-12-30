import json
from datetime import datetime
from pathlib import Path
from compression import zstd

DATA = Path.home() / "c9-data" / "stl-hackathon-2026-grid-starter-main"
ROLES = ["top", "jungle", "mid", "bot", "support"]
path = DATA / "lol" / "events_2754338_grid.jsonl.zst"

targets = [90, 150]
seconds_seen = []  # (ゲーム内の秒, 現実の時刻)
shown_keys = False

with zstd.open(path, "rt", encoding="utf-8") as f:
    for line in f:
        if '"seriesState"' not in line:
            continue
        env = json.loads(line)
        for ev in env["events"]:
            st = ev.get("seriesState")
            if not st or not st.get("games"):
                continue
            g = st["games"][0]
            secs = (g.get("clock") or {}).get("currentSeconds")
            if secs is None:
                continue
            seconds_seen.append((secs, env["occurredAt"]))

            if not shown_keys and g.get("teams"):
                print("game.team keys (途中の状態):", list(g["teams"][0].keys()))
                print("player keys (途中の状態):", list(g["teams"][0]["players"][0].keys()))
                shown_keys = True

            if targets and secs >= targets[0]:
                targets.pop(0)
                print(f"\n--- Game 1 at {secs}s ---")
                for team in g.get("teams", []):
                    for i, pl in enumerate(team.get("players", [])):
                        print(team.get("name"), ROLES[i], pl.get("name"), pl.get("position"))
        if seconds_seen and seconds_seen[-1][0] > 300:
            break

# 最初の5分間で、時計がどれくらい細かく更新されているか
early = [(s, t) for s, t in seconds_seen if s <= 300]
print(f"\nevents in first 5 min: {len(early)}, distinct clock values: {len({s for s, _ in early})}")
print("first 10 (clock s, real time):")
for s, t in early[:10]:
    print(s, t)