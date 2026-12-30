import csv
import json
from datetime import datetime
from pathlib import Path
from compression import zstd

DATA = Path.home() / "c9-data" / "stl-hackathon-2026-grid-starter-main"
event_file = DATA / "lol" / "events_2754338_grid.jsonl.zst"

# 1. metaフォルダのCSVの列名
print("=== meta files ===")
for p in sorted((DATA / "meta").glob("*.csv")):
    with open(p, encoding="utf-8") as f:
        print(p.name, "->", f.readline().strip())

# 2. 最後のseriesStateと、Game1の選手1人の位置の記録を集める
final_state = None
track = []
with zstd.open(event_file, "rt", encoding="utf-8") as f:
    for line in f:
        env = json.loads(line)
        for ev in env.get("events", []):
            st = ev.get("seriesState")
            if not st:
                continue
            final_state = st
            games = st.get("games") or []
            if games and not games[0].get("finished"):
                try:
                    pl = games[0]["teams"][0]["players"][0]
                    if pl.get("position"):
                        track.append((env["occurredAt"], pl.get("name"), pl["position"]))
                except (KeyError, IndexError, TypeError):
                    pass

# 3. 構造（キーの一覧）
g = final_state["games"][0]
t = g["teams"][0]
p = t["players"][0]
print("\nseriesState keys:", list(final_state.keys()))
print("game keys:", list(g.keys()))
print("game.team keys:", list(t.keys()))
print("player keys:", list(p.keys()))
small = {k: v for k, v in p.items() if not isinstance(v, (list, dict)) or k in ("character", "position")}
print("player example:", json.dumps(small, ensure_ascii=False)[:1000])

# 4. ゲームごとのドラフト順と、誰が何を使ったか
for gi, g in enumerate(final_state["games"], 1):
    names = {tm["id"]: f'{tm.get("name")}({tm.get("side")})' for tm in g["teams"]}
    actions = g.get("draftActions") or []
    print(f"\n=== Game {gi} draft ({len(actions)} actions) ===")
    if actions:
        print("raw first action:", json.dumps(actions[0], ensure_ascii=False)[:400])
    for a in sorted(actions, key=lambda a: int(a.get("sequenceNumber", 0))):
        who = (a.get("drafter") or {}).get("id")
        champ = (a.get("draftable") or {}).get("name")
        print(f'{a.get("sequenceNumber"):>3} {a.get("type"):5} {names.get(who, who)} {champ}')
    for tm in g["teams"]:
        picks = [(pl.get("name"), (pl.get("character") or {}).get("name")) for pl in tm.get("players", [])]
        print(tm.get("side"), tm.get("name"), "WIN" if tm.get("won") else "", picks)

# 5. 位置の記録がどれくらい細かいか
print("\n=== position track (Game 1, 1 player) ===")
print("points:", len(track))
if len(track) > 1:
    times = [datetime.fromisoformat(ts.replace("Z", "+00:00")) for ts, _, _ in track]
    gaps = sorted((b - a).total_seconds() for a, b in zip(times, times[1:]))
    print("median gap (s):", gaps[len(gaps) // 2], " max gap (s):", gaps[-1])
    mid = len(track) // 2
    for row in track[:3] + track[mid:mid + 3]:
        print(row)