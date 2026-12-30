import csv
import json
from pathlib import Path

try:
    from compression import zstd  # Python 3.14以上（今回はこちら）
except ImportError:
    import zstandard as zstd      # Python 3.13以下

# データの置き場所（ホーム/c9-data の中に展開したフォルダ）
DATA = Path.home() / "c9-data" / "stl-hackathon-2026-grid-starter-main"

if not DATA.exists():
    raise SystemExit(f"フォルダが見つかりません: {DATA}")

lol = DATA / "lol"

# 1. 試合一覧（series.csv）を読む
with open(lol / "series.csv", encoding="utf-8") as f:
    series = list(csv.DictReader(f))
print(f"LoL series: {len(series)}")
print("columns:", list(series[0].keys()))
print("first row:", series[0])

# 2. イベントデータのファイルを1つ見つけて、最初の1件を表示
event_file = next(lol.rglob("events_*_grid.jsonl.zst"))
print("\nfile:", event_file.name)

with zstd.open(event_file, "rt", encoding="utf-8") as f:
    first = json.loads(next(f))
print(json.dumps(first, indent=2, ensure_ascii=False)[:3000])