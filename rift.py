"""
Summoner's Rift geometry shared by the macro builders and the app's map charts.

Coordinates are GRID's game units: (0, 0) is the blue base corner (bottom-left) and the
red base is top-right, so y - x > 0 is the top half of the map and y - x < 0 the bottom half.
Camp positions are the standard Summoner's Rift spawn points.
"""
import math

CAMPS = {
    "blue": {"Blue buff": (3821, 8101), "Gromp": (2288, 8448), "Wolves": (3783, 6495),
             "Raptors": (6923, 5453), "Red buff": (7765, 4020), "Krugs": (8394, 2641)},
    "red": {"Blue buff": (11032, 6990), "Gromp": (12703, 6444), "Wolves": (11008, 8387),
            "Raptors": (7852, 9573), "Red buff": (7101, 10900), "Krugs": (6476, 12142)},
}
PITS = {"Dragon": (9866, 4414), "Baron / Grubs": (5007, 10471)}

# Rough lane centre lines, used only for drawing the map.
LANE_LINES = {
    "top": [(1100, 3600), (1300, 13600), (11300, 13900)],
    "mid": [(3300, 3300), (11600, 11600)],
    "bot": [(3600, 1100), (13600, 1300), (13900, 11300)],
}


def in_base(x, y):
    return (x < 4200 and y < 4200) or (x > 10700 and y > 10700)


def half(x, y):
    """Which half of the map a point is in: 'top' (top lane side) or 'bot' (dragon side)."""
    return "top" if y - x > 0 else "bot"


def lane_of(x, y, margin=0):
    """'top', 'mid' or 'bot' if the point is inside a lane corridor, else None.
    Widths were set from where laners stand at 3-8 min (95% of top laners have x < 1900);
    margin widens every corridor (a ganking jungler often stands at the lane's edge)."""
    if in_base(x, y):
        return None
    if (x < 1900 + margin and y > 4500) or (y > 13100 - margin and x < 10500):
        return "top"
    if (y < 1900 + margin and x > 4500) or (x > 12950 - margin and y < 10500):
        return "bot"
    if abs(y - x) < 1000 + margin and 4800 < (x + y) / 2 < 10200:
        return "mid"
    return None


def nearest_camp(x, y, max_dist=1600):
    """(camp owner side, camp name) of the closest jungle camp, or (None, None) if none is close."""
    best, best_d = (None, None), max_dist
    for owner, camps in CAMPS.items():
        for name, (cx, cy) in camps.items():
            d = math.hypot(x - cx, y - cy)
            if d < best_d:
                best, best_d = (owner, name), d
    return best
