"""
Tune and test the next-pick model (predict.py) on every game in drafts.csv.

The model is replayed in date order and only ever sees games played before the pick it
predicts. The first 40% of games are history only, the next 30% pick the weights and the
last 30% measure accuracy. Output: ~/c9-data/processed/pick_backtest.json (read by the app).

Run:  python build_predictor.py   (after build_drafts.py)
"""
import json
import time

import pandas as pd

from build_drafts import OUT as DRAFTS
from draft import ban_backtest
from predict import backtest

OUT = DRAFTS.parent / "pick_backtest.json"


def main():
    start = time.time()
    drafts = pd.read_csv(DRAFTS, dtype={"series_id": str, "game": str, "team_id": str, "player_id": str})
    result = backtest(drafts)
    result["bans"] = ban_backtest(drafts, result["weights"])
    OUT.write_text(json.dumps(result, indent=2))
    t, base = result["test"], result["test_baseline"]
    print(f"weights: {result['weights']}")
    print(f"test {result['test_period'][0]} to {result['test_period'][1]}: {t['picks']} picks")
    print(f"  top-1 {t['top1']:.1%}  top-5 {t['top5']:.1%}  top-10 {t['top10']:.1%}  "
          f"(role + recent picks only: top-1 {base['top1']:.1%}, top-5 {base['top5']:.1%})")
    b = result["bans"]["with_habits"]
    print(f"bans: top-1 {b['top1']:.1%}  top-5 {b['top5']:.1%}  (without team habits: "
          f"top-5 {result['bans']['without']['top5']:.1%})")
    print(f"saved -> {OUT}  ({time.time() - start:.0f}s)")


if __name__ == "__main__":
    main()
