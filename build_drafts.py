import csv
import json
import time
from collections import Counter
from pathlib import Path
from compression import zstd

DATA = Path.home() / "c9-data" / "stl-hackathon-2026-grid-starter-main"
OUT_DIR = Path.home() / "c9-data" / "processed"  # 加工データもリポジトリの外に置く
OUT_DIR.mkdir(exist_ok=True)

ROLES = ["top", "jungle", "mid", "bot", "support"]  # playersの並び順 = ロール（要検証）
SLOT = {7: "B1", 8: "R1", 9: "R2", 10: "B2", 11: "B3", 12: "R3",
        17: "R4", 18: "B4", 19: "B5", 20: "R5"}

# パッチ情報（games.csv）
patches = {}
with open(DATA / "meta" / "games.csv", encoding="utf-8") as f:
    for r in csv.DictReader(f):
        patches[(r["series_id"], r["game_number"])] = r["patch"]

with open(DATA / "lol" / "series.csv", encoding="utf-8") as f:
    series = list(csv.DictReader(f))

rows = []
start = time.time()
for i, s in enumerate(series, 1):
    # ファイルの最後のseriesState（シリーズ終了時の状態）だけを使う
    last_line = None
    with zstd.open(DATA / s["file"], "rt", encoding="utf-8") as f:
        for line in f:
            if '"seriesState"' in line:
                last_line = line
    if last_line is None:
        continue
    state = None
    for ev in json.loads(last_line).get("events", []):
        if ev.get("seriesState"):
            state = ev["seriesState"]
    if not state:
        continue

    for gi, g in enumerate(state.get("games") or [], 1):
        game_no = str(g.get("sequenceNumber") or gi)
        teams = {t["id"]: t for t in g.get("teams") or []}
        # (チームID, チャンピオン) -> (選手名, ロール)
        who = {}
        for t in teams.values():
            for idx, pl in enumerate(t.get("players") or []):
                champ = (pl.get("character") or {}).get("name")
                if champ:
                    who[(t["id"], champ)] = (pl.get("name"), ROLES[idx] if idx < 5 else "?")
        for a in g.get("draftActions") or []:
            tid = (a.get("drafter") or {}).get("id")
            champ = (a.get("draftable") or {}).get("name")
            t = teams.get(tid, {})
            seq = int(a.get("sequenceNumber", 0))
            is_pick = a.get("type") == "pick"
            player, role = who.get((tid, champ), ("", "")) if is_pick else ("", "")
            rows.append({
                "series_id": s["series_id"], "event": s["event"], "stage": s["stage"],
                "date": s["scheduled_start"][:10], "game": game_no,
                "patch": patches.get((s["series_id"], game_no), ""),
                "seq": seq, "slot": SLOT.get(seq, ""), "action": a.get("type"),
                "team": t.get("name", tid), "side": t.get("side", ""),
                "won": t.get("won", ""), "champion": champ,
                "player": player, "role": role,
            })
    if i % 25 == 0: