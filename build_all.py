"""
Run the whole pipeline in order: drafts, lane swaps, champions, macro tables, pick predictor.

Run:  python build_all.py            (build_champions.py needs internet for Riot's Data Dragon;
                                       it is skipped with a warning if the download fails)
"""
import subprocess
import sys
import time

STEPS = ["build_drafts.py", "build_laneswaps.py", "build_champions.py", "build_macro.py", "build_predictor.py"]
OPTIONAL = {"build_champions.py"}   # only adds ranged-top stats and the role-limited support rule


def main():
    start = time.time()
    for script in STEPS:
        print(f"\n=== {script} ===", flush=True)
        result = subprocess.run([sys.executable, script])
        if result.returncode != 0:
            if script in OPTIONAL:
                print(f"warning: {script} failed (no internet?); continuing without it")
                continue
            sys.exit(f"{script} failed; fix it and run build_all.py again")
    print(f"\nAll tables built in {time.time() - start:.0f}s. Now run: streamlit run app.py")


if __name__ == "__main__":
    main()
