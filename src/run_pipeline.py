"""Run the project pipeline locally, in dependency order (the same graph as the Airflow DAG).

    python src/run_pipeline.py                  # build stage only: local files, no downloads, no models
    python src/run_pipeline.py --stages collect score build    # everything
    python src/run_pipeline.py --from sentiment_hourly         # one task and everything after it
    python src/run_pipeline.py --only final_datasets final_evaluation
    python src/run_pipeline.py --list

Stops at the first failing task. Each run is appended to data/processed/pipeline_runs.csv
(task, start, seconds, exit code), so the time each step takes is on record.
"""
import argparse
import csv
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from pipeline_graph import BY_NAME, downstream, order  # noqa: E402

LOG = ROOT / "data" / "processed" / "pipeline_runs.csv"


def select(args):
    tasks = order()
    if args.only:
        unknown = set(args.only) - set(BY_NAME)
        if unknown:
            raise SystemExit(f"unknown task(s): {', '.join(sorted(unknown))}")
        return [t for t in tasks if t.name in args.only]
    if args.from_:
        keep = downstream(args.from_)
        tasks = [t for t in tasks if t.name in keep]
    return [t for t in tasks if t.stage in args.stages]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--stages", nargs="+", default=["build"], choices=["collect", "score", "build"])
    p.add_argument("--from", dest="from_", nargs="+")
    p.add_argument("--only", nargs="+")
    p.add_argument("--list", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    if args.list:
        for t in order():
            print(f"{t.stage:8} {t.name:24} <- {', '.join(t.needs) or '-'}")
        return
    tasks = select(args)
    py = sys.executable
    LOG.parent.mkdir(parents=True, exist_ok=True)
    new = not LOG.exists()
    with open(LOG, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["task", "started_utc", "seconds", "exit_code"])
        for t in tasks:
            cmd = t.command.replace("python ", f'"{py}" ', 1)
            print(f"\n== {t.name}: {t.command}", flush=True)
            if args.dry_run:
                continue
            start = time.time()
            code = subprocess.call(cmd, shell=True, cwd=ROOT)
            w.writerow([t.name, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        round(time.time() - start, 1), code])
            f.flush()
            if code != 0:
                raise SystemExit(f"{t.name} failed with exit code {code}")
    print(f"\n{len(tasks)} task(s) done")


if __name__ == "__main__":
    main()
