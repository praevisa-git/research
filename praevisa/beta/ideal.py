"""Roll-call ideal points estimated from real votes (replaces the synthetic CHES+noise MEPs).

Method: MEP x vote matrix (FOR=+1, AGAINST=-1; abstention and absence missing), each vote
centred, missing cells filled by iterative low-rank SVD (soft-impute). The leading
dimensions are the MEPs' ideal points. Comparable in spirit to W-NOMINATE/optimal
classification; fast enough to refit weekly.

``pull`` turns ideal points into a vote-specific defection signal: given the group lines on
a vote (from voting lists, or the committee vote), the cutting direction is the axis from the
AGAINST camp's centre to the FOR camp's centre. An MEP who sits on the far side of their own
group, towards the other camp, has a positive pull.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import htv


def estimate(mv: pd.DataFrame, dims: int = 3, iters: int = 15, min_votes: int = 50) -> pd.DataFrame:
    x = mv[mv.position.isin(["FOR", "AGAINST"])]
    x = x.assign(y=np.where(x.position == "FOR", 1.0, -1.0))
    M = x.pivot_table(index="member_id", columns="vote_id", values="y", aggfunc="first")
    M = M[M.notna().sum(1) >= min_votes]
    obs = M.notna().to_numpy()
    A = M.to_numpy()
    mu = np.nanmean(A, 0)
    A = np.where(obs, A - mu, 0.0)
    Z = A.copy()
    for _ in range(iters):
        U, s, Vt = np.linalg.svd(Z, full_matrices=False)
        L = (U[:, :dims] * s[:dims]) @ Vt[:dims]
        Z = np.where(obs, A, L)
    U, s, Vt = np.linalg.svd(Z, full_matrices=False)
    pts = U[:, :dims] * s[:dims] / np.sqrt(obs.shape[1])
    out = pd.DataFrame(pts, index=M.index, columns=[f"d{i+1}" for i in range(dims)])
    out.attrs["explained"] = (s[:dims] ** 2 / (s ** 2).sum()).round(3).tolist()
    return out


def pull(rows: pd.DataFrame, lines: pd.Series, pts: pd.DataFrame) -> np.ndarray:
    """Vote-specific pull for MEP rows of ONE vote.

    rows: member_id, group_code. lines: group_code -> FOR/AGAINST/ABSTENTION.
    Returns pull relative to own group's mean (0 where undefined).
    """
    P = pts.reindex(rows.member_id).to_numpy()
    line = rows.group_code.map(lines).to_numpy()
    fm, am = line == "FOR", line == "AGAINST"
    ok = ~np.isnan(P[:, 0])
    if (fm & ok).sum() == 0 or (am & ok).sum() == 0:
        return np.zeros(len(rows))
    cf, ca = np.nanmean(P[fm & ok], 0), np.nanmean(P[am & ok], 0)
    u = cf - ca
    n = np.linalg.norm(u)
    if n == 0:
        return np.zeros(len(rows))
    proj = np.where(ok, (np.nan_to_num(P) - (cf + ca) / 2) @ (u / n), np.nan)
    # towards the other camp: FOR-line members pulled by negative projection, AGAINST by positive
    raw = np.where(fm, -proj, np.where(am, proj, np.nan))
    g = pd.Series(raw).groupby(rows.group_code.to_numpy()).transform("mean").to_numpy()
    rel = raw - g
    return np.nan_to_num(rel / n * 2)  # scale by camp distance
