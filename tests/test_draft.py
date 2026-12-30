import pandas as pd
import pytest

from draft import (
    DraftState,
    LABELS,
    NO_BAN,
    ORDER,
    first_selection,
    first_selection_advice,
)


def test_pro_draft_order_starts_with_b1_and_second_ban_phase_with_second_pick_team():
    assert ORDER[6] == ("blue", "pick")
    assert LABELS[6] == "B1"
    assert ORDER[12:16] == [
        ("red", "ban"),
        ("blue", "ban"),
        ("red", "ban"),
        ("blue", "ban"),
    ]


@pytest.mark.parametrize(
    ("step_count", "our_side", "after_now", "until_last"),
    [
        (6, "blue", (2, 0), (4, 2)),
        (7, "red", (0, 0), (4, 2)),
    ],
    ids=["b1", "r1"],
)
def test_draft_windows_count_opponent_actions(
    step_count, our_side, after_now, until_last
):
    state = DraftState([f"champion-{step}" for step in range(step_count)], our_side)

    assert state.window_after_now(our_side) == after_now
    assert state.window_until_last(our_side) == until_last


def test_window_after_now_is_none_at_our_last_pick():
    state = DraftState([f"champion-{step}" for step in range(18)], "blue")

    assert state.window_after_now("blue") is None


def test_unavailable_ignores_no_ban_and_includes_fearless_locks():
    state = DraftState(["Ahri", NO_BAN, "Ahri"], "blue")

    assert state.unavailable(fearless={"Jinx", "Ahri"}) == {"Ahri", "Jinx"}


def _first_selection_drafts():
    games = [("red", "red"), ("blue", "blue"), ("red", "red"), ("blue", "red")]
    rows = []
    for game, (first_side, winner_side) in enumerate(games, start=1):
        for side in (first_side, "blue" if first_side == "red" else "red"):
            rows.append({
                "date": pd.Timestamp("2026-03-01"),
                "series_id": "series-1",
                "game": str(game),
                "seq": 7 if side == first_side else 8,
                "team_id": side,
                "team": f"Team {side.title()}",
                "side": side,
                "won": side == winner_side,
                "league": "LCK",
            })
    return pd.DataFrame(rows)


def test_first_selection_can_have_a_red_side_first_pick_team():
    teams = first_selection(_first_selection_drafts())
    red_team = teams[(teams["game"] == "1") & (teams["side"] == "red")].iloc[0]

    assert bool(red_team["first_pick"])


def test_first_selection_advice_uses_handmade_game_data():
    teams = first_selection(_first_selection_drafts())

    advice, table = first_selection_advice(teams)
    overall = table[table["League"] == "All"].iloc[0]

    assert overall["Games"] == 4
    assert overall["Blue side wins %"] == 25.0
    assert overall["First pick team wins %"] == 75.0
    assert overall["Red side picked first"] == 2
    assert "clearly favors taking **the first pick** (50 pts)" in advice