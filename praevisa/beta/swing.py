"""Swing-MEP map (letter deliverable 2).

For each MEP: how often they leave their group's line, overall and in the file's policy
area (the plenary votes whose responsible committee matches), plus how often their national
delegation leaves as a bloc. Rates are shrunk towards the level above (group -> MEP -> MEP in
area) so that an MEP with few votes is not ranked on noise.

The combined swing score is a logistic model fitted on past votes. ``validate`` measures,
out of sample, whether the score ranks the MEPs who actually defect above those who don't,
on each vote. That is the claim the map makes, and it is tested, not assumed.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import htv

PRIOR_GROUP = 40.0   # pseudo-votes pulling an MEP's rate to the group rate
PRIOR_AREA = 15.0    # pseudo-votes pulling an MEP's area rate to their overall rate
PRIOR_DELEG = 40.0
EPS = 1e-4


def _logit(p):
    p = np.clip(p, EPS, 1 - EPS)
    return np.log(p / (1 - p))


def _area_mask(v: pd.DataFrame, committees: list[str] | None) -> pd.Series:
    if not committees:
        return pd.Series(False, index=v.index)
    pat = "|".join(committees)
    return v.committee_code.fillna("").str.contains(pat)


@dataclass
class Rates:
    mep: pd.DataFrame          # per member_id: n, d, rate, area_n, area_d, area_rate, abst_share
    group: pd.Series           # per group_code: defection rate
    deleg: pd.Series           # per national_party_id: smoothed rate


def fit_rates(mv: pd.DataFrame, area_votes: set) -> Rates:
    """Compute shrunk defection rates from the MEP-vote rows in ``mv``."""
    x = mv[mv.defected.notna()]
    grp = x.groupby("group_code").defected.mean()
    per = x.groupby("member_id").agg(n=("defected", "size"), d=("defected", "sum"),
                                     group_code=("group_code", "last"))
    g = per.group_code.map(grp).fillna(grp.mean())
    per["rate"] = (per.d + PRIOR_GROUP * g) / (per.n + PRIOR_GROUP)
    xa = x[x.vote_id.isin(area_votes)]
    a = xa.groupby("member_id").defected.agg(area_n="size", area_d="sum")
    per = per.join(a).fillna({"area_n": 0, "area_d": 0})
    per["area_rate"] = (per.area_d + PRIOR_AREA * per.rate) / (per.area_n + PRIOR_AREA)
    dx = x[x.defected == 1]
    per["abst_share"] = (dx.position.eq("ABSTENTION").groupby(dx.member_id).mean()
                         .reindex(per.index))
    per["abst_share"] = per.abst_share.fillna(per.abst_share.median())
    # delegation: share of votes where the national party's majority left the group line
    dp = (x.groupby(["vote_id", "national_party_id"]).defected.mean() > 0.5).astype(float)
    dl = dp.groupby(level=1).agg(["sum", "size"])
    base = dp.mean()
    deleg = (dl["sum"] + PRIOR_DELEG * base) / (dl["size"] + PRIOR_DELEG)
    turnout = mv.groupby("member_id").voted.mean()
    per["turnout"] = turnout.reindex(per.index)
    return Rates(per, grp, deleg)


def features(rows: pd.DataFrame, rates: Rates, area_votes: set) -> np.ndarray:
    m = rates.mep
    g = rows.group_code.map(rates.group).fillna(rates.group.mean()).to_numpy()
    r = rows.member_id.map(m.rate).to_numpy()
    r = np.where(np.isnan(r), g, r)
    ar = rows.member_id.map(m.area_rate).to_numpy()
    ar = np.where(np.isnan(ar), r, ar)
    in_area = rows.vote_id.isin(area_votes).to_numpy()
    area_feat = np.where(in_area, _logit(ar) - _logit(r), 0.0)
    dl = rows.national_party_id.map(rates.deleg).fillna(rates.deleg.median()).to_numpy()
    return np.column_stack([np.ones(len(rows)), _logit(g), _logit(r) - _logit(g), area_feat,
                            _logit(dl)])


def fit_logistic(X: np.ndarray, y: np.ndarray, l2: float = 1.0, iters: int = 25) -> np.ndarray:
    w = np.zeros(X.shape[1])
    for _ in range(iters):
        p = 1 / (1 + np.exp(-X @ w))
        grad = X.T @ (p - y) + l2 * np.r_[0, w[1:]]
        H = (X * (p * (1 - p))[:, None]).T @ X + l2 * np.diag(np.r_[0, np.ones(len(w) - 1)])
        w -= np.linalg.solve(H, grad)
    return w


def _auc(score: np.ndarray, y: np.ndarray) -> float:
    pos = y == 1
    n1, n0 = pos.sum(), (~pos).sum()
    if n1 == 0 or n0 == 0:
        return np.nan
    ranks = pd.Series(score).rank().to_numpy()
    return (ranks[pos].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)


def validate(split_date: str = "2026-03-01", committees: list[str] | None = None,
             min_defectors: int = 5) -> dict:
    """Out-of-sample test: fit on votes before ``split_date``, score votes on or after it.

    Reports pooled AUC and the mean within-vote AUC (on each test vote with at least
    ``min_defectors`` defectors: does the score rank that vote's defectors above the loyalists?).
    Compared against two baselines: group rate only, and MEP's raw overall rate.
    """
    v = htv.votes()
    mv = htv.member_votes()
    area = set(v[_area_mask(v, committees)].index) if committees else set(
        v[v.committee_code.notna()].index)
    train_ids = set(v[v.date < split_date].index)
    tr = mv[mv.vote_id.isin(train_ids)]
    te = mv[~mv.vote_id.isin(train_ids) & mv.defected.notna()]
    # fit rates on first 70% of training period, weights on the rest (no leakage into test)
    tdates = v.loc[list(train_ids)].date.sort_values()
    cut = tdates.iloc[int(len(tdates) * 0.7)]
    early = mv[mv.vote_id.isin(set(v[v.date < cut].index))]
    late = tr[~tr.vote_id.isin(set(early.vote_id)) & tr.defected.notna()]
    area_by_committee = _area_votes_by_committee(v)
    r_early = fit_rates(early, area)
    X = _features_area_aware(late, early, v, area_by_committee, r_early)
    w = fit_logistic(X, late.defected.to_numpy())
    r_full = fit_rates(tr, area)
    Xte = _features_area_aware(te, tr, v, area_by_committee, r_full)
    y = te.defected.to_numpy()
    scores = {
        "group rate only": Xte[:, 1],
        "MEP overall rate": Xte[:, 1] + Xte[:, 2],
        "full swing score": Xte @ w,
    }
    out = {"split_date": split_date, "train_votes": len(train_ids),
           "test_votes": int(te.vote_id.nunique()), "test_pairs": int(len(te)),
           "test_defection_rate": float(y.mean()), "weights": w.round(3).tolist(),
           "pooled_auc": {}, "within_vote_auc": {}, "top10pct_capture": {}}
    te = te.assign(_y=y)
    keep = te.groupby("vote_id")._y.transform("sum") >= min_defectors
    for name, s in scores.items():
        out["pooled_auc"][name] = round(float(_auc(s, y)), 3)
        t = te.assign(_s=s)[keep]
        aucs = t.groupby("vote_id").apply(lambda d: _auc(d._s.to_numpy(), d._y.to_numpy()),
                                          include_groups=False)
        out["within_vote_auc"][name] = round(float(aucs.mean()), 3)
        # share of each vote's defectors found in that vote's top 10% of scores
        def cap(d):
            k = max(1, int(len(d) * 0.1))
            top = d.nlargest(k, "_s")
            return top._y.sum() / d._y.sum()
        out["top10pct_capture"][name] = round(float(t.groupby("vote_id").apply(
            cap, include_groups=False).mean()), 3)
    out["n_votes_within"] = int(te[keep].vote_id.nunique())
    return out


def _area_votes_by_committee(v: pd.DataFrame) -> dict[str, set]:
    d: dict[str, set] = {}
    for vid, cc in v.committee_code.dropna().items():
        for c in cc.split("|"):
            d.setdefault(c, set()).add(vid)
    return d


def _features_area_aware(rows, hist, v, area_by_committee, rates) -> np.ndarray:
    """Like ``features`` but the area is each row's own vote's committee(s)."""
    x = hist[hist.defected.notna()]
    rows = rows.copy()
    rows["_cc"] = rows.vote_id.map(v.committee_code)
    area_rate = np.full(len(rows), np.nan)
    m = rates.mep
    for c, ids in area_by_committee.items():
        sel = (rows._cc.fillna("").str.contains(c)).to_numpy()
        if not sel.any():
            continue
        xa = x[x.vote_id.isin(ids)].groupby("member_id").defected.agg(["sum", "size"])
        base = rows.member_id[sel].map(m.rate)
        s = rows.member_id[sel].map(xa["sum"]).fillna(0)
        n = rows.member_id[sel].map(xa["size"]).fillna(0)
        area_rate[sel] = ((s + PRIOR_AREA * base) / (n + PRIOR_AREA)).to_numpy()
    X = features(rows, rates, set())
    r = np.exp(X[:, 1] + X[:, 2]) / (1 + np.exp(X[:, 1] + X[:, 2]))
    ar = np.where(np.isnan(area_rate), r, area_rate)
    X[:, 3] = _logit(ar) - _logit(r)
    return X


def swing_map(committees: list[str], member_ids: list[int] | None = None,
              shortlist: int = 20, since: str | None = None) -> pd.DataFrame:
    """The deliverable: one row per MEP with their record and swing score.

    ``committees``: the file's committees (e.g. ["ITRE", "IMCO", "INTA"]) defining the policy
    area. ``member_ids``: restrict to these MEPs (e.g. the committees' full members); default
    is every MEP in office.
    """
    v = htv.votes()
    mv = htv.member_votes()
    if since:
        mv = mv[mv.vote_id.isin(set(v[v.date >= since].index))]
    area = set(v[_area_mask(v, committees)].index)
    rates = fit_rates(mv, area)
    roster = htv.current_roster()
    if member_ids is not None:
        roster = roster.loc[roster.index.intersection(member_ids)]
    m = rates.mep.reindex(roster.index)
    out = roster.join(m[["n", "d", "rate", "area_n", "area_d", "area_rate", "abst_share",
                         "turnout"]])
    out["deleg_bloc_rate"] = out.national_party_id.map(rates.deleg)
    # score = P(defect) on an in-area vote, using validated weights from the latest fit
    tmp = pd.DataFrame({"member_id": out.index, "group_code": out.group_code,
                        "national_party_id": out.national_party_id,
                        "vote_id": next(iter(area)) if area else -1})
    X = features(tmp, rates, area)
    w = _current_weights()
    out["swing_score"] = 1 / (1 + np.exp(-(X @ w)))
    out.loc[out.group_code.isin(htv.NO_LINE_GROUPS), "swing_score"] = np.nan
    # Shortlist: the top swingers inside each group, not overall. Ranked overall, the list is
    # all fringe-group rebels, whose defections rarely change an outcome; a lobbyist needs
    # the likeliest defectors in every group whose line could decide the vote.
    per_group = max(1, shortlist // max(1, out.group_code.nunique() - 1))
    out["rank_in_group"] = out.groupby("group_code").swing_score.rank(ascending=False)
    out["shortlist"] = out.rank_in_group <= per_group
    cols = ["name", "group_code", "country_code", "national_party_short_label", "n", "d",
            "rate", "area_n", "area_d", "area_rate", "deleg_bloc_rate", "abst_share",
            "turnout", "swing_score", "rank_in_group", "shortlist"]
    return out[cols].sort_values("swing_score", ascending=False)


_WEIGHTS: np.ndarray | None = None


def _current_weights() -> np.ndarray:
    """Fit weights on the most recent 30% of votes, with rates from the earlier 70%."""
    global _WEIGHTS
    if _WEIGHTS is None:
        v = htv.votes()
        mv = htv.member_votes()
        cut = v.date.sort_values().iloc[int(len(v) * 0.7)]
        early = mv[mv.vote_id.isin(set(v[v.date < cut].index))]
        late = mv[mv.vote_id.isin(set(v[v.date >= cut].index)) & mv.defected.notna()]
        r = fit_rates(early, set())
        X = _features_area_aware(late, early, v, _area_votes_by_committee(v), r)
        _WEIGHTS = fit_logistic(X, late.defected.to_numpy())
    return _WEIGHTS


def delegations(committees: list[str], min_size: int = 3) -> pd.DataFrame:
    """National delegations (>= min_size MEPs): how often each leaves its group as a bloc,
    overall and in the policy area. The EPP-DE vs EPP-FR kind of split lives here."""
    v = htv.votes()
    mv = htv.member_votes()
    area = set(v[_area_mask(v, committees)].index)
    x = mv[mv.defected.notna()]
    dp = x.groupby(["vote_id", "group_code", "country_code", "national_party_short_label"]
                   ).defected.agg(["mean", "size"])
    dp = dp[dp["size"] >= min_size].reset_index()
    dp["bloc"] = dp["mean"] > 0.5
    dp["area"] = dp.vote_id.isin(area)
    out = dp.groupby(["group_code", "country_code", "national_party_short_label"]).agg(
        votes=("bloc", "size"), bloc_defection=("bloc", "mean"))
    ar = dp[dp.area].groupby(["group_code", "country_code", "national_party_short_label"]).agg(
        area_votes=("bloc", "size"), area_bloc_defection=("bloc", "mean"))
    roster = htv.current_roster()
    size = roster.groupby(["group_code", "country_code", "national_party_short_label"]).size()
    return (out.join(ar).join(size.rename("meps_now")).dropna(subset=["meps_now"])
            .sort_values("area_bloc_defection", ascending=False))
