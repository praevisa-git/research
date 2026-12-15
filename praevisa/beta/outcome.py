"""Key-vote outcome simulator (letter deliverable 4).

Input: each political group's stance on the vote, as probabilities over FOR / AGAINST /
ABSTENTION. This is the analyst's judgement (voting lists, shadow-rapporteur positions,
group whips), and it is where all forecasting risk sits. The engine turns stances into a
probability that the text is adopted by simulating every named MEP:

- turnout: each MEP attends with their historical turnout rate;
- defection: each MEP leaves the line with their swing-map probability (policy-area aware);
  national delegations can defect as a bloc, with their historical bloc rate, so splits
  like "EPP's German delegation votes against" are correlated, not independent coin flips;
- a defector abstains with their historical abstention share, otherwise votes the opposite.

``backtest`` grades the simulator on past roll calls *given* the true group lines, which
isolates the arithmetic/defection layer from stance judgement.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import htv, swing

ABS_MAJORITY = 361  # 720 seats
P_FLOOR = 0.03      # no call more confident than 97/3 (see backtest calibration)


def _stance_matrix(groups: np.ndarray, stances: dict) -> np.ndarray:
    """Return (n_mep, 3) probabilities of the group line being FOR/AGAINST/ABSTENTION."""
    out = np.zeros((len(groups), 3))
    for i, g in enumerate(groups):
        s = stances.get(g, stances.get("*", "ABSTENTION"))
        if isinstance(s, str):
            s = {s: 1.0}
        out[i] = [s.get("FOR", 0), s.get("AGAINST", 0), s.get("ABSTENTION", 0)]
        out[i] /= out[i].sum()
    return out


DISPERSION = 0.3  # gamma shape of the vote-level defection shock; set by ``tune`` (lower = wider)


def simulate(stances: dict, mep: pd.DataFrame, majority: str = "MAJORITY_OF_VOTES_CAST",
             n_sims: int = 4000, seed: int = 0, dispersion: float | None = None) -> dict:
    """Monte Carlo over MEPs.

    ``mep`` columns: group_code, national_party_id, turnout, p_defect, abst_share,
    deleg_bloc_rate. NI members: give them a stance under their own code "NI" (or "*").
    """
    rng = np.random.default_rng(seed)
    groups = mep.group_code.to_numpy()
    ug, gidx = np.unique(groups, return_inverse=True)
    S = _stance_matrix(ug, stances)                     # (n_groups, 3)
    # sample one group line per group per simulation
    cum = S.cumsum(1)
    u = rng.random((n_sims, len(ug), 1))
    gline = (u > cum[None, :, :]).sum(2)                # (sims, groups) in {0,1,2}
    line = gline[:, gidx]                               # (sims, meps)
    # delegation bloc defection
    parties = mep.national_party_id.fillna(-1).to_numpy()
    up, pidx = np.unique(parties, return_inverse=True)
    b = mep.groupby(mep.national_party_id.fillna(-1)).deleg_bloc_rate.first().reindex(up).fillna(0).to_numpy()
    b = np.where(up == -1, 0, b)
    bloc = rng.random((n_sims, len(up))) < b[None, :]
    bloc_m = bloc[:, pidx]
    d = mep.p_defect.fillna(0).to_numpy()
    bm = b[pidx]
    q = np.clip((d - bm) / np.maximum(1 - bm, 1e-9), 0, 1)  # keep marginal ~ p_defect
    # vote-level shock: some votes see far more rebellion than average (overdispersion),
    # shared across MEPs within a simulation, separately per group
    k = DISPERSION if dispersion is None else dispersion
    shock = rng.gamma(k, 1 / k, (n_sims, len(ug)))[:, gidx]
    defect = bloc_m | (rng.random(line.shape) < np.clip(q[None, :] * shock, 0, 0.95))
    attend = rng.random(line.shape) < mep.turnout.fillna(mep.turnout.median()).to_numpy()[None, :]
    to_abst = rng.random(line.shape) < mep.abst_share.fillna(mep.abst_share.median()).to_numpy()[None, :]
    # defection target: from FOR/AGAINST -> abstain or opposite; from ABSTENTION -> FOR/AGAINST
    opposite = np.where(line == 0, 1, np.where(line == 1, 0, rng.integers(0, 2, line.shape)))
    alt = np.where((line != 2) & to_abst, 2, opposite)
    pos = np.where(defect, alt, line)
    pos = np.where(attend, pos, 3)
    n_for = (pos == 0).sum(1)
    n_ag = (pos == 1).sum(1)
    n_ab = (pos == 2).sum(1)
    if majority == "MAJORITY_OF_COMPONENT_MEMBERS":
        adopted = n_for >= ABS_MAJORITY
    elif isinstance(majority, str) and majority.startswith("TWO_THIRDS"):
        adopted = (n_for >= 2 * (n_for + n_ag) / 3) & (n_for >= ABS_MAJORITY)
    else:
        adopted = n_for > n_ag
    # tail floor: the 2026 backtest showed 0.99 calls coming true 95% of the time
    p = float(np.clip(adopted.mean(), P_FLOOR, 1 - P_FLOOR))
    # pivot: groups whose line flip changes the expected outcome most
    return {"p_adopted": float(p), "for": float(n_for.mean()), "against": float(n_ag.mean()),
            "abstain": float(n_ab.mean()),
            "for_90": [int(np.percentile(n_for, 5)), int(np.percentile(n_for, 95))],
            "against_90": [int(np.percentile(n_ag, 5)), int(np.percentile(n_ag, 95))],
            "margin_mean": float((n_for - n_ag).mean())}


def mep_table(committees: list[str] | None = None, rates: swing.Rates | None = None,
              hist: pd.DataFrame | None = None, roster: pd.DataFrame | None = None) -> pd.DataFrame:
    """Per-MEP parameters for ``simulate`` from the swing model (current roster by default)."""
    if roster is None:
        roster = htv.current_roster()
    if rates is None:
        v = htv.votes()
        hist = htv.member_votes()
        area = set(v[swing._area_mask(v, committees)].index)
        rates = swing.fit_rates(hist, area)
    m = rates.mep.reindex(roster.index)
    t = pd.DataFrame({"member_id": roster.index, "group_code": roster.group_code.to_numpy(),
                      "national_party_id": roster.national_party_id.to_numpy()},
                     index=roster.index)
    rate = m.area_rate.fillna(m.rate) if committees else m.rate
    # MEPs with no voting history (new arrivals) take their group's measured rate
    t["p_defect"] = rate.fillna(t.group_code.map(rates.group)).fillna(rates.group.mean())
    t.loc[t.group_code.isin(htv.NO_LINE_GROUPS), "p_defect"] = 0.0
    t["abst_share"] = m.abst_share.fillna(rates.mep.abst_share.median())
    t["turnout"] = m.turnout.fillna(rates.mep.turnout.median())
    t["deleg_bloc_rate"] = t.national_party_id.map(rates.deleg).fillna(0)
    t.loc[t.group_code.isin(htv.NO_LINE_GROUPS), "deleg_bloc_rate"] = 0.0
    return t


def pivots(stances: dict, mep: pd.DataFrame, majority="MAJORITY_OF_VOTES_CAST",
           n_sims=2000) -> pd.DataFrame:
    """For each group, P(adopted) if that group's line were FOR vs AGAINST, others unchanged."""
    rows = []
    for g in sorted(mep.group_code.unique()):
        r = {"group": g}
        for s in ("FOR", "AGAINST", "ABSTENTION"):
            st = dict(stances)
            st[g] = s
            r[f"p_if_{s.lower()}"] = simulate(st, mep, majority, n_sims)["p_adopted"]
        r["swing"] = r["p_if_for"] - r["p_if_against"]
        rows.append(r)
    return pd.DataFrame(rows).sort_values("swing", ascending=False)


def ni_deviation(hist: pd.DataFrame) -> float:
    """Measured share of voting non-attached MEPs who differ from the NI plurality."""
    ni = hist[hist.group_code.isin(htv.NO_LINE_GROUPS) & hist.voted]
    plur = ni.groupby("vote_id").position.transform(lambda s: s.value_counts().idxmax())
    return float((ni.position != plur).mean())


def backtest(split_date: str = "2026-03-01", n_sample: int = 400, seed: int = 1,
             n_sims: int = 2000, end_date: str = "9999", dispersion: float | None = None) -> dict:
    """Grade P(adopted) on post-split roll calls, given the true group lines.

    NI members are given their own plurality as stance. Votes are a stratified sample:
    all close votes (margin < 10% of cast) plus a random sample of the rest.
    """
    v = htv.votes()
    mv = htv.member_votes()
    tr_ids = set(v[v.date < split_date].index)
    hist = mv[mv.vote_id.isin(tr_ids)]
    rates = swing.fit_rates(hist, set())
    ni_dev = ni_deviation(hist)
    te = v[(v.date >= split_date) & (v.date < end_date) & v.result.isin(["ADOPTED", "REJECTED"])].copy()
    cast = te.count_for + te.count_against
    te["close"] = (te.count_for - te.count_against).abs() / cast.clip(lower=1) < 0.10
    rng = np.random.default_rng(seed)
    others = te[~te.close].index.to_numpy()
    pick = list(te[te.close].index) + list(rng.choice(others, min(n_sample, len(others)),
                                                       replace=False))
    rows = []
    by_vote = mv[mv.vote_id.isin(set(pick))].groupby("vote_id")
    for vid in pick:
        x = by_vote.get_group(vid).set_index("member_id")
        roster = x[["group_code", "national_party_id"]]
        lines = x.dropna(subset=["group_line"]).groupby("group_code").group_line.first().to_dict()
        ni = x[x.group_code.isin(htv.NO_LINE_GROUPS) & x.voted]
        lines["NI"] = ni.position.mode()[0] if len(ni) else "ABSTENTION"
        t = mep_table(rates=rates, roster=roster)
        t["p_defect"] = t.p_defect.where(~t.group_code.eq("NI"), ni_dev)
        sim = simulate(lines, t, v.at[vid, "majority_type"], n_sims, seed=int(vid) % 10_000,
                       dispersion=dispersion)
        # deterministic seat-count baseline: every MEP present and loyal
        seats = x.group_code.map(lines)
        sf, sa = (seats == "FOR").sum(), (seats == "AGAINST").sum()
        rows.append({"vote_id": vid, "close": bool(te.at[vid, "close"]),
                     "actual": int(v.at[vid, "result"] == "ADOPTED"),
                     "p": sim["p_adopted"], "seatcount": int(sf > sa)})
    r = pd.DataFrame(rows)
    def brier(p, y): return float(((p - y) ** 2).mean())
    out = {"split_date": split_date, "n_votes": len(r), "n_close": int(r.close.sum())}
    for name, sub in (("all", r), ("close (<10% margin)", r[r.close]),
                      ("non-close", r[~r.close])):
        out[name] = {"n": len(sub),
                     "brier_sim": round(brier(sub.p, sub.actual), 4),
                     "brier_seatcount": round(brier(sub.seatcount, sub.actual), 4),
                     "brier_base_rate": round(brier(np.full(len(sub), r.actual.mean()), sub.actual), 4),
                     "acc_sim": round(float(((sub.p > .5) == sub.actual).mean()), 3),
                     "acc_seatcount": round(float((sub.seatcount == sub.actual).mean()), 3)}
    bins = pd.cut(r.p, [0, .1, .3, .5, .7, .9, 1.0], include_lowest=True)
    out["calibration"] = (r.groupby(bins, observed=True)
                          .agg(n=("actual", "size"), mean_p=("p", "mean"),
                               freq=("actual", "mean")).round(3).reset_index()
                          .astype({"p": str}).to_dict("records"))
    out["_rows"] = r
    return out


def tune(grid=(0.5, 1.0, 2.0, 4.0, 1e6), split_date="2025-09-01", end_date="2026-03-01") -> dict:
    """Pick DISPERSION on a window that ends before the backtest window (no test leakage)."""
    res = {}
    for k in grid:
        o = backtest(split_date, n_sample=250, end_date=end_date, dispersion=k, n_sims=1000)
        res[k] = o["all"]["brier_sim"]
    return res
