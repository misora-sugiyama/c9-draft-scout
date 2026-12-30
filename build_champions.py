"""
Download champion info (class tags, attack range) from Riot's Data Dragon,
so the app can spot strategies such as ranged-top metas.

Output: ~/c9-data/processed/champions.csv

Run:  python build_champions.py
"""
import csv
import json
import os
import ssl
import urllib.request
from pathlib import Path

PROCESSED = Path(os.environ.get("C9_DATA", Path.home() / "c9-data" / "processed"))
OUT = PROCESSED / "champions.csv"
DRAFTS = PROCESSED / "drafts.csv"
DDRAGON = "https://ddragon.leagueoflegends.com"
RANGED_FROM = 300  # base attack range at or above this counts as ranged

# Champions whose range depends on form or level: label them by how they play in lane.
RANGED_OVERRIDES = {"Jayce": True, "Gnar": True, "Kayle": True, "Nidalee": True, "Elise": True}

try:
    import certifi  # installed together with streamlit; fixes certificate errors on some Macs
    CONTEXT = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    CONTEXT = ssl.create_default_context()


def get_json(url):
    with urllib.request.urlopen(url, timeout=30, context=CONTEXT) as r:
        return json.load(r)


def champion_rows(data):
    rows = []
    for c in data.values():
        attack_range = c["stats"]["attackrange"]
        rows.append({
            "champion": c["name"],
            "ranged": RANGED_OVERRIDES.get(c["name"], attack_range >= RANGED_FROM),
            "attack_range": attack_range,
            "class": c["tags"][0] if c["tags"] else "",
            "tags": "|".join(c["tags"]),
        })
    return sorted(rows, key=lambda r: r["champion"])


def main():
    version = get_json(f"{DDRAGON}/api/versions.json")[0]
    data = get_json(f"{DDRAGON}/cdn/{version}/data/en_US/champion.json")["data"]
    rows = champion_rows(data)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Data Dragon {version}: {len(rows)} champions "
          f"({sum(r['ranged'] for r in rows)} ranged) -> {OUT}")

    # Every champion name in the GRID drafts should be found here.
    if DRAFTS.exists():
        known = {r["champion"] for r in rows}
        with open(DRAFTS, encoding="utf-8") as f:
            used = {r["champion"] for r in csv.DictReader(f) if r["champion"]}
        missing = sorted(used - known)
        print("names in drafts not found in Data Dragon:", missing or "none")


if __name__ == "__main__":
    main()
