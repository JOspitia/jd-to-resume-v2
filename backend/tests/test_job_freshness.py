"""
Tests for :mod:`domain.job_freshness`.

The buckets are the granularity the boards publish; the mapping rounds a
requested window up, so a posting of today survives a "last hour" filter.
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

from domain.job_freshness import (
    BUCKET_24H,
    BUCKET_3D,
    BUCKET_7D,
    BUCKET_30D,
    resolve_freshness_bucket,
)


def test_no_window_stays_no_window() -> None:
    assert resolve_freshness_bucket(None) is None


def test_a_short_window_is_rounded_up_to_the_smallest_bucket() -> None:
    assert resolve_freshness_bucket(3600) == BUCKET_24H


def test_a_window_that_matches_a_bucket_is_kept() -> None:
    assert resolve_freshness_bucket(BUCKET_24H) == BUCKET_24H
    assert resolve_freshness_bucket(BUCKET_3D) == BUCKET_3D
    assert resolve_freshness_bucket(BUCKET_7D) == BUCKET_7D
    assert resolve_freshness_bucket(BUCKET_30D) == BUCKET_30D


def test_a_window_between_two_buckets_is_rounded_up() -> None:
    assert resolve_freshness_bucket(BUCKET_24H + 1) == BUCKET_3D
    assert resolve_freshness_bucket(BUCKET_3D + 1) == BUCKET_7D
    assert resolve_freshness_bucket(BUCKET_7D + 1) == BUCKET_30D


def test_a_window_longer_than_the_biggest_bucket_has_no_cutoff() -> None:
    assert resolve_freshness_bucket(BUCKET_30D + 1) is None


def test_a_non_positive_window_is_left_untouched() -> None:
    """The caller keeps rejecting it instead of silently widening it."""
    assert resolve_freshness_bucket(0) == 0
    assert resolve_freshness_bucket(-10) == -10
