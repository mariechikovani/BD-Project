"""Purged and embargoed cross-validation for overlapping financial targets.

A 7-day or 30-day forward return made on consecutive days shares most of its future
prices with its neighbours (their correlation is about 0.85, Section 5.4.2). Ordinary
k-fold cross-validation then puts almost the same target in the training and the test
fold, and the score looks better than it is. Following López de Prado (2018,
Advances in Financial Machine Learning, ch. 7):

- purging removes every training row whose target window [t, label_end] overlaps the
  time span covered by the test rows' target windows;
- the embargo also removes training rows that start shortly after the test block, since
  their inputs (rolling features) still carry information from the test period.

Two splitters are provided:

- purged_walk_forward: expanding window, the model is only ever trained on the past and
  tested on the next block. This is the main scheme for the final evaluation.
- purged_kfold: contiguous blocks in time, training on both sides of the test block.
  Useful when the sample is small, as with the bi-weekly data.

Both take the prediction times and the end time of each target window, so they work for
daily, weekly and bi-weekly rows alike. Rows of both coins at the same time stay together.
"""
import numpy as np
import pandas as pd


def _blocks(times, n_blocks):
    uniq = np.sort(pd.unique(times))
    return np.array_split(uniq, n_blocks)


def _purge(train_mask, times, label_end, test_start, test_end, embargo):
    overlap = (times <= test_end) & (label_end >= test_start)
    after = (times > test_end) & (times <= test_end + embargo)
    return train_mask & ~overlap & ~after


def purged_kfold(times, label_end, n_splits=5, embargo=pd.Timedelta(0)):
    """Yield (train_idx, test_idx) for contiguous time blocks with purging and embargo."""
    times = pd.DatetimeIndex(times)
    label_end = pd.DatetimeIndex(label_end)
    for block in _blocks(times, n_splits):
        test = times.isin(block)
        test_start, test_end = times[test].min(), label_end[test].max()
        train = _purge(~test, times, label_end, test_start, test_end, embargo)
        yield np.flatnonzero(train), np.flatnonzero(test)


def purged_walk_forward(times, label_end, n_splits=5, min_train_fraction=0.4, embargo=pd.Timedelta(0)):
    """Yield (train_idx, test_idx): train on the past only, purged of any target window that
    reaches into the test block, then test on the next block of time."""
    times = pd.DatetimeIndex(times)
    label_end = pd.DatetimeIndex(label_end)
    uniq = np.sort(pd.unique(times))
    first_test = int(len(uniq) * min_train_fraction)
    for block in np.array_split(uniq[first_test:], n_splits):
        if len(block) == 0:
            continue
        test = times.isin(block)
        test_start = times[test].min()
        train = (times < test_start) & (label_end <= test_start - embargo)
        if train.sum() == 0:
            continue
        yield np.flatnonzero(train), np.flatnonzero(test)


def check_no_leak(times, label_end, train_idx, test_idx):
    """True if no training target window reaches past the start of the test rows (a window
    that ends exactly at the first test boundary only shares that one price, which is
    already known at the test boundary)."""
    times = pd.DatetimeIndex(times)
    label_end = pd.DatetimeIndex(label_end)
    test_start, test_end = times[test_idx].min(), label_end[test_idx].max()
    tr_t, tr_e = times[train_idx], label_end[train_idx]
    return not bool(((tr_t <= test_end) & (tr_e > test_start)).any())
