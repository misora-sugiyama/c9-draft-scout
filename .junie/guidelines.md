# Guidelines for Junie: C9 Draft Scout

C9 Draft Scout is a Streamlit app for League of Legends coaches (Cloud9 x JetBrains hackathon,
Category 2). It reads small tables built from the official GRID esports data.

## Project layout
- `build_drafts.py`, `build_laneswaps.py`, `build_champions.py`, `build_macro.py`, `build_predictor.py`:
  turn the GRID event files into CSV tables in `~/c9-data/processed/`.
- `predict.py`: next-pick model. `draft.py`: draft order, draft-room advice, support rules, First Selection.
- `macro.py`: objectives, jungle routes, support roams. `rift.py`: map geometry. `report.py`: HTML report.
- `app.py`: the Streamlit app (Pre-match prep and Draft room modes).
- `setup_data.py`: on first start, loads the GRID starter data (lol/ and meta/) and runs the build scripts.

## Rules
- Never commit data. The GRID data and anything derived from it (CSV, JSON, HTML reports) stay
  outside the repository; `.gitignore` already excludes them.
- Tests must not need the GRID data. Build small DataFrames or lists inside the test instead.
- Use pytest. Put tests in `tests/`. Keep test names descriptive, for example `test_b1_is_step_7`.
- In `draft.py`, "blue" and "red" in `ORDER` mean the draft position (first pick / second pick),
  not the map side: under Riot's First Selection rule (2026) red side can pick first.
- Do not change how the app behaves without asking first. If a test finds a bug, explain it before fixing it.
- Python 3.14, 4-space indentation, PEP 8. Docstrings say why, not only what.

## How to run
- App: `streamlit run app.py` (or the "Streamlit app" run configuration).
- Tests: `python -m pytest tests -q`.
