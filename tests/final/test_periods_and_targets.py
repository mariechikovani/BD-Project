import numpy as np
import pandas as pd

from create_volatility_targets import window_stats
from derivatives_features import last_before, window_mean
from text_pipeline.sentiment_v2_periods import assign_boundary


def test_text_goes_to_the_next_boundary_only():
    b = pd.date_range("2023-01-09", periods=3, freq="7D", tz="UTC")
    times = pd.Series(pd.to_datetime(["2023-01-02 00:00", "2023-01-08 23:59", "2023-01-09 00:00",
                                      "2023-01-01 23:59", "2023-02-01 00:00"], utc=True))
    got = assign_boundary(times, b, 7)
    assert got[0] == b[0] and got[1] == b[0]
    assert got[2] == b[1]            # published at the boundary: used from the next one
    assert pd.isna(got[3])           # before the first window
    assert pd.isna(got[4])           # after the last boundary


def test_realised_volatility_matches_definition():
    # the window needs one return at or before its start, as in the real data
    idx = pd.date_range("2022-12-31 01:00", periods=96, freq="h", tz="UTC")
    r = pd.Series(np.tile([0.01, -0.02, 0.005], 32), index=idx)
    t = pd.DatetimeIndex([pd.Timestamp("2023-01-02", tz="UTC")])
    n, rv, ret, rmax = window_stats(r, t, 24)
    window = r[(r.index > t[0] - pd.Timedelta(hours=24)) & (r.index <= t[0])]
    assert n[0] == 24
    assert np.isclose(rv[0], np.sqrt((window ** 2).sum()))
    assert np.isclose(ret[0], window.sum())
    assert np.isclose(rmax[0], 0.02)


def test_futures_values_come_from_before_the_boundary():
    s = pd.Series([1.0, 2.0, 3.0], index=pd.to_datetime(["2023-01-01 16:00", "2023-01-02 00:00",
                                                          "2023-01-02 08:00"], utc=True))
    t = pd.DatetimeIndex([pd.Timestamp("2023-01-02", tz="UTC")])
    assert last_before(s, t, strict=True)[0] == 1.0      # 5-minute snapshot stamped at t: not yet known
    assert last_before(s, t, strict=False)[0] == 2.0     # funding rate set at t: known at t
    assert window_mean(s, t - pd.Timedelta(days=1), t, closed_right=True)[0] == 1.5


def test_window_without_earlier_data_is_left_empty():
    idx = pd.date_range("2023-01-01 01:00", periods=48, freq="h", tz="UTC")
    r = pd.Series(0.01, index=idx)
    n, rv, _, _ = window_stats(r, pd.DatetimeIndex([pd.Timestamp("2023-01-02", tz="UTC")]), 24)
    assert n[0] == 0 and np.isnan(rv[0])
