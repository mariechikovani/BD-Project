"""Checks on the built final datasets (reads project files; skipped if they are not built)."""
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
FILES = {f: ROOT / f"data/integrated/final_{f}_dataset.csv" for f in ("daily", "weekly", "biweekly")}


@pytest.mark.parametrize("freq", FILES)
def test_no_input_from_after_the_boundary(freq):
    path = FILES[freq]
    if not path.exists():
        pytest.skip("final datasets not built")
    d = pd.read_csv(path)
    t = pd.to_datetime(d.prediction_time_utc, utc=True)
    assert not d.duplicated(["asset", "prediction_time_utc"]).any()
    assert (pd.to_datetime(d.target_end_utc, utc=True) > t).all()
    if freq == "daily":
        for tk in ("aapl", "msft", "nvda", "spy"):
            assert (pd.to_datetime(d[f"{tk}_session_date"], utc=True) < t).all()
    else:
        for tk in ("aapl", "spy"):
            assert (pd.to_datetime(d[f"{tk}_session_date"], utc=True) < t).all()
    assert set(d.period) <= {"development", "crosses_into_2025", "holdout_2025"}
    assert not any("phi" in c or "vader" in c for c in d.columns)
