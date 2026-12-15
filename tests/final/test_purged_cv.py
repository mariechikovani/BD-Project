import numpy as np
import pandas as pd

from purged_cv import check_no_leak, purged_kfold, purged_walk_forward


def daily(n=200, horizon=7):
    t = pd.date_range("2023-01-01", periods=n, freq="D", tz="UTC")
    return t, t + pd.Timedelta(days=horizon)


def test_walk_forward_trains_only_on_finished_targets():
    t, end = daily()
    splits = list(purged_walk_forward(t, end, n_splits=4))
    assert len(splits) == 4
    for tr, te in splits:
        assert end[tr].max() <= t[te].min()
        assert check_no_leak(t, end, tr, te)


def test_embargo_removes_more_rows():
    t, end = daily()
    plain = [len(tr) for tr, _ in purged_walk_forward(t, end, n_splits=4)]
    emb = [len(tr) for tr, _ in purged_walk_forward(t, end, n_splits=4, embargo=pd.Timedelta(days=5))]
    assert all(e == p - 5 for e, p in zip(emb, plain))


def test_kfold_purges_overlapping_targets_on_both_sides():
    t, end = daily(100, 7)
    for tr, te in purged_kfold(t, end, n_splits=5, embargo=pd.Timedelta(days=2)):
        assert not set(tr) & set(te)
        assert check_no_leak(t, end, tr, te)
        test_start, test_end = t[te].min(), end[te].max()
        after = t[tr][t[tr] > test_end]
        assert after.empty or after.min() > test_end + pd.Timedelta(days=2)


def test_ordinary_split_would_leak():
    t, end = daily(100, 7)
    tr, te = np.arange(0, 50), np.arange(50, 100)
    assert not check_no_leak(t, end, tr, te)


def test_rows_of_both_coins_stay_together():
    t = pd.date_range("2023-01-02", periods=60, freq="7D", tz="UTC")
    times = t.append(t)
    end = times + pd.Timedelta(days=7)
    for tr, te in purged_walk_forward(times, end, n_splits=3):
        assert set(times[te]).isdisjoint(set(times[tr]))
