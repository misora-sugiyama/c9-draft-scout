import json
from collections import Counter
from pathlib import Path
from compression import zstd

DATA = Path.home() / "c9-data" / "stl-hackathon-2026-grid-starter-main"
event_file = DATA / "lol" / "events_2754338_grid.jsonl.zst"  # series.csvの1行目の試合

type_counts = Counter()   # イベントの種類ごとの回数
pos_counts = Counter()    # 位置情報を含むイベントの種類ごとの回数
examples = {}             # ピック/バンの例を1つずつ保存
n_env = 0

with zstd.open(event_file, "rt", encoding="utf-8") as f:
    for line in f:
        env = json.loads(line)
        n_env += 1
        for ev in env.get("events", []):
            t = ev["type"]
            type_counts[t] += 1
            if '"position"' in json.dumps(ev):
                pos_counts[t] += 1
            if t in ("team-banned-character", "team-picked-character") and t not in examples:
                examples[t] = ev

print("envelopes:", n_env)

print("\n=== イベントの種類と回数 ===")
for t, c in type_counts.most_common():
    print(f"{c:6d}  {t}")

print("\n=== 位置情報を含むイベント（上位15） ===")
for t, c in pos_counts.most_common(15):
    print(f"{c:6d}  {t}")

def slim(ev):
    # stateは巨大なので、中身がわかる部分だけ取り出す
    return {
        "keys": list(ev.keys()),
        "actor": {k: ev["actor"].get(k) for k in ("type", "id", "stateDelta")},
        "action": ev.get("action"),
        "target": {k: ev["target"].get(k) for k in ("type", "id", "stateDelta")},
    }

for t, ev in examples.items():
    print(f"\n=== 例: {t} ===")
    print(json.dumps(slim(ev), indent=2, ensure_ascii=False)[:1500])