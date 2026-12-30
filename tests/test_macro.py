import pandas as pd

from macro import counter_pick_value


def _counter_pick_data():
    picks = []
    lane_gold = []
    samples = [
        ("top", True, 10),
        ("top", False, 10),
        ("mid", True, 10),
        ("mid", False, 9),
    ]

    for role, blue_later, count in samples:
        for game_number in range(count):
            game = f"{role}-{blue_later}-{game_number}"
            blue_seq, red_seq = (2, 1) if blue_later else (1, 2)
            blue_nw, red_nw = (200, 0) if blue_later else (0, 100)
            if role == "top":
                blue_won = game_number < (8 if blue_later else 4)
            else:
                blue_won = game_number % 2 == 0

            for side, seq, won in (
                ("blue", blue_seq, blue_won),
                ("red", red_seq, not blue_won),
            ):
                team_id = f"{game}-{side}"
                picks.append({
                    "series_id": "series-1",
                    "game": game,
                    "team_id": team_id,
                    "role": role,
                    "side": side,
                    "seq": seq,
                    "won": won,
                })
                lane_gold.append({
                    "series_id": "series-1",
                    "game": game,
                    "team_id": team_id,
                    "role": role,
                    "nw14": blue_nw if side == "blue" else red_nw,
                })

    return pd.DataFrame(picks), pd.DataFrame(lane_gold)


def test_counter_pick_value_measures_gold_and_win_edges_with_minimum_samples():
    picks, lane_gold = _counter_pick_data()

    result = counter_pick_value(picks, lane_gold)

    assert result["Role"].tolist() == ["Top"]
    assert result.iloc[0]["Games"] == 20
    assert result.iloc[0]["Lane gold at 14:00"] == 150
    assert result.iloc[0]["Win rate edge (pts)"] == 20.0