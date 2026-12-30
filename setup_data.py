"""
Get the GRID starter data and build the tables when they are missing.

The GRID data is licensed for the hackathon and may not be bundled with the project, so a fresh
clone and the hosted demo both start without it. On first start the app calls prepare(), which
loads the League of Legends part of the official starter repository (lol/ and meta/, about
360 MB) and runs the build scripts. Later starts find the tables and skip all of this.

Run it by hand:  python setup_data.py
Folders: C9_GRID (the starter data) and C9_DATA (the built tables), as in the build scripts.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = "cloud9esports/stl-hackathon-2026-grid-starter"
BRANCH = "main"
FOLDERS = ("lol", "meta")   # the Valorant folders are not needed
HERE = Path(__file__).resolve().parent
GRID = Path(os.environ.get("C9_GRID", Path.home() / "c9-data" / "stl-hackathon-2026-grid-starter-main"))
PROCESSED = Path(os.environ.get("C9_DATA", Path.home() / "c9-data" / "processed"))
NEEDED = ("drafts.csv", "laneswaps.csv", "objectives.csv", "jungle.csv", "jungle_paths.csv",
          "roams.csv", "lane_gold.csv", "pick_backtest.json")
# After build_drafts.py the other steps only read drafts.csv and the event files, so they run side by side.
PARALLEL = ("build_laneswaps.py", "build_macro.py", "build_predictor.py", "build_champions.py")
OPTIONAL = {"build_champions.py"}   # needs Riot's Data Dragon; the app works without it
LABELS = {"build_drafts.py": "drafts and roles", "build_laneswaps.py": "lane swaps",
          "build_macro.py": "objectives, jungle routes, roams and lane gold",
          "build_predictor.py": "pick and ban model tests", "build_champions.py": "champion classes"}

_lock = threading.Lock()   # one setup at a time, however many visitors arrive


def tables_ready():
    return all((PROCESSED / name).exists() for name in NEEDED)


def grid_ready():
    return (GRID / "lol" / "series.csv").exists() and (GRID / "meta" / "games.csv").exists()


def _download_with_git(target):
    url = f"https://github.com/{REPO}.git"
    subprocess.run(["git", "clone", "--depth", "1", "--filter=blob:none", "--sparse", "-q", "-b", BRANCH,
                    url, str(target)], check=True)
    subprocess.run(["git", "-C", str(target), "sparse-checkout", "set", *FOLDERS], check=True)


def _download_files(target):
    """Without git: list the repository once, then fetch the needed files in parallel."""
    api = f"https://api.github.com/repos/{REPO}/git/trees/{BRANCH}?recursive=1"
    with urllib.request.urlopen(api, timeout=60) as r:
        tree = json.load(r)["tree"]
    paths = [t["path"] for t in tree if t["type"] == "blob" and t["path"].split("/")[0] in FOLDERS]

    def fetch(path):
        dest = target / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/{path}", timeout=120) as r:
            dest.write_bytes(r.read())

    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(fetch, paths))


def download_grid(log=print):
    """Load lol/ and meta/ of the starter repository into GRID."""
    target = GRID.with_name(GRID.name + ".partial")
    shutil.rmtree(target, ignore_errors=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    start = time.time()
    if shutil.which("git"):
        _download_with_git(target)
    else:
        _download_files(target)
    if GRID.exists():
        shutil.rmtree(GRID)
    target.rename(GRID)
    log(f"GRID starter data loaded ({time.time() - start:.0f} s).")


def _run(scripts, env, log):
    """Run build scripts side by side; return the ones that failed."""
    logs = {s: tempfile.TemporaryFile(mode="w+") for s in scripts}   # a file, so a chatty script never blocks
    procs = {s: subprocess.Popen([sys.executable, str(HERE / s)], cwd=HERE, env=env,
                                 stdout=subprocess.DEVNULL, stderr=logs[s], text=True) for s in scripts}
    start, failed = time.time(), []
    for script, proc in procs.items():
        proc.wait()
        logs[script].seek(0)
        err = logs[script].read()
        if proc.returncode == 0:
            log(f"Built {LABELS[script]} ({time.time() - start:.0f} s).")
        elif script in OPTIONAL:
            log(f"Skipped {LABELS[script]} (no internet access to Riot's Data Dragon).")
        else:
            failed.append(script)
            log(f"{script} failed: {(err or '').strip().splitlines()[-1:] or ['unknown error']}")
    return failed


def prepare(log=print):
    """Make sure the tables exist: load the GRID data if needed, then build. Returns True when ready."""
    with _lock:
        if tables_ready():
            return True
        if not grid_ready():
            log("Loading the League of Legends part of the GRID starter data from the official repository "
                f"(github.com/{REPO})…")
            download_grid(log)
        env = {**os.environ, "C9_GRID": str(GRID), "C9_DATA": str(PROCESSED)}
        PROCESSED.mkdir(parents=True, exist_ok=True)
        log("Working out every player's role from the drafts…")
        if _run(["build_drafts.py"], env, log):
            return False
        log("Building the rest side by side…")
        if _run(list(PARALLEL), env, log):
            return False
        return tables_ready()


if __name__ == "__main__":
    start = time.time()
    ok = prepare()
    print(f"{'Ready' if ok else 'Setup failed'} in {time.time() - start:.0f} s. Now run: streamlit run app.py")
    sys.exit(0 if ok else 1)
