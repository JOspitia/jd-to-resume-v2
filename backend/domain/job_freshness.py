"""
backend.domain.job_freshness
============================

The age buckets job boards really expose, and the mapping from a window
the user asked for to the bucket that window belongs to.

Why buckets and not a hard cutoff
---------------------------------
A board does not publish "posted 47 minutes ago": it publishes a *date*
and a coarse age. A hard cutoff (``now - 3600`` for "the last hour")
throws away every posting of the same day, which is exactly what the user
did not ask for. The buckets are the granularities the boards expose, so
the window is rounded **up** to the smallest bucket that covers it:

    3600  -> 24 h      (the board's smallest bucket)
    86400 -> 24 h
    604800 -> 7 d
    > 30 d -> no cutoff

The same bucket is used for the request to the board (``f_TPR``) and for
the local filter, so both sides agree on what "last week" means.
"""

from __future__ import annotations

#: The buckets the boards expose, in seconds, smallest first.
BUCKET_24H = 24 * 60 * 60
BUCKET_3D = 3 * 24 * 60 * 60
BUCKET_7D = 7 * 24 * 60 * 60
BUCKET_30D = 30 * 24 * 60 * 60

#: The buckets, ordered, smallest first.
FRESHNESS_BUCKETS: tuple[int, ...] = (BUCKET_24H, BUCKET_3D, BUCKET_7D, BUCKET_30D)


def resolve_freshness_bucket(seconds: int | None) -> int | None:
    """Map a requested window to the smallest board bucket that covers it.

    ``None`` means "no window", and stays ``None``: the user asked for
    every posting, whatever its age.

    A window longer than the biggest bucket (30 days) also maps to
    ``None``: the board has no bucket for it, so no cutoff is applied.

    A non-positive window is returned untouched, so the caller keeps
    rejecting it instead of silently widening it.
    """
    if seconds is None:
        return None
    if seconds <= 0:
        return seconds
    for bucket in FRESHNESS_BUCKETS:
        if seconds <= bucket:
            return bucket
    return None


__all__ = [
    "BUCKET_24H",
    "BUCKET_3D",
    "BUCKET_7D",
    "BUCKET_30D",
    "FRESHNESS_BUCKETS",
    "resolve_freshness_bucket",
]
