"""Contested-votes evaluation: does anything here beat the baselines where it matters?

Contested = a plenary roll call decided by less than 60-40 of votes cast, or on which a
major group (EPP, S&D, PfE, ECR, Renew) split with under 80% cohesion. Uncontested votes are
excluded: "always For" / "always adopted" already get them right, so they flatter any model.

Everything is fitted on votes before ``split`` and scored on votes on or after it.

MEP level (3-way FOR/AGAINST/ABSTENTION log loss, MEPs who voted):
  base rate       constant distribution of positions on past contested votes ("always For" made
                  probabilistic, so log loss is finite)
  group line      P(own group's line) = 1 - group's past contested defection rate
  swing           MEP's own shrunk defection rate (policy-area aware)
  swing+ideal     swing plus the MEP's ideal-point pull toward the other camp on this vote
The last three need the group lines. Two versions are scored:
  oracle lines    the lines actually taken (what voting lists/whips tell you, at best)
  committee lines the lines each group took in the committee's final vote on the same file
                  (a genuinely ex-ante signal; only for FINAL plenary votes on files in the
                  committee corpus: a final committee vote says nothing about an amendment)

Vote level (P(adopted), binary log loss and Brier): base rate, seat count from lines,
simulator with swing, simulator with swing+ideal.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import committee as C, htv, ideal, outcome, swing

MAJOR = ["EPP", "SD", "PFE", "ECR", "RENEW"]
POS = ["FOR", "AGAINST", "ABSTENTION"]


def contested_ids(v: pd.DataFrame, mv: pd.DataFrame) -> set:
    cast = (v.count_for + v.count_against).clip(lower=1)
    close = (v.count_for - v.count_against).abs() / cast < 0.2
    coh = (mv[mv.group_code.isin(MAJOR)].drop_duplicates(["vote_id", "group_code"])
           .groupby("vote_id").group_cohesion.min())
    split = coh.reindex(v.index) < 0.8
    return set(v[(close | split) & v.result.isin(["ADOPTED", "REJECTED"])].index)


def _probs(line: np.ndarray, d: np.ndarray, ab: np.ndarray) -> np.ndarray:
    """(n,3) position probabilities from group line, defection prob and abstention share."""
    P = np.zeros((len(line), 3))
    for k, pos in enumerate(POS):
        is_line = line == pos
        P[is_line, k] = 1 - d[is_line]
    li = pd.Series(line).map({p: i for i, p in enumerate(POS)}).to_numpy()
    for k in range(3):
        off = (li != k) & ~np.isnan(li)
        # share of the defection mass going to position k
        if k == 2:
            share = np.where(li == 2, 0, ab)
        else:
            share = np.where(li == 2, 0.5, 1 - ab)
        P[off, k] = d[off] * share[off]
    return np.clip(P, 1e-4, 1)


def _features(rows, rates, pts, lines_by_vote, area_by_committee, v, hist):
    X = swing._features_area_aware(rows, hist, v, area_by_committee, rates)
    pull = np.zeros(len(rows))
    for vid, idx in rows.groupby("vote_id").indices.items():
        ln = lines_by_vote.get(vid)
        if ln is not None:
            pull[idx] = ideal.pull(rows.iloc[idx], ln, pts)
    return np.column_stack([X, pull])


def run(split: str = "2026-03-01", n_sims: int = 1000, max_votes: int | None = None,
        seed: int = 0) -> dict:
    v, mv = htv.votes(), htv.member_votes()
    con = contested_ids(v, mv)
    train = set(v[v.date < split].index)
    tdates = v.loc[list(train)].date.sort_values()
    cut = tdates.iloc[int(len(tdates) * 0.7)]
    early = mv[mv.vote_id.isin(set(v[v.date < cut].index))]
    hist = mv[mv.vote_id.isin(train)]
    abc = swing._area_votes_by_committee(v)
    actual_lines = (mv.dropna(subset=["group_line"]).drop_duplicates(["vote_id", "group_code"])
                    .set_index(["vote_id", "group_code"]).group_line)
    lines_by_vote = {vid: s.droplevel(0) for vid, s in actual_lines.groupby(level=0)}

    # --- fit defection model on late-train contested votes (rates/ideal from early-train)
    late = mv[mv.vote_id.isin(train & con) & ~mv.vote_id.isin(set(early.vote_id))
              & mv.defected.notna()]
    r_e, p_e = swing.fit_rates(early, set()), ideal.estimate(early)
    Xl = _features(late, r_e, p_e, lines_by_vote, abc, v, early)
    w_swing = swing.fit_logistic(Xl[:, :5], late.defected.to_numpy())
    w_full = swing.fit_logistic(Xl, late.defected.to_numpy())

    # --- test rows
    r_t, p_t = swing.fit_rates(hist, set()), ideal.estimate(hist)
    ni_dev = outcome.ni_deviation(hist)
    test_votes = sorted(con - train)
    if max_votes:
        test_votes = list(np.random.default_rng(seed).choice(test_votes, max_votes, replace=False))
    te = mv[mv.vote_id.isin(set(test_votes)) & mv.voted & mv.group_line.notna()].copy()
    tr_con = hist[hist.vote_id.isin(con) & hist.voted]
    base = tr_con.position.value_counts(normalize=True).reindex(POS).to_numpy()
    g_def = tr_con[tr_con.defected.notna()].groupby("group_code").defected.mean()
    g_ab = (tr_con[tr_con.defected == 1].position.eq("ABSTENTION")
            .groupby(tr_con[tr_con.defected == 1].group_code).mean())
    ab = te.member_id.map(r_t.mep.abst_share).fillna(te.group_code.map(g_ab)).fillna(.3).to_numpy()

    def mep_scores(te, lines_by_vote_used):
        line = np.array([lines_by_vote_used.get(vid, pd.Series()).get(g, None)
                         for vid, g in zip(te.vote_id, te.group_code)], dtype=object)
        has = pd.notna(line)
        y = te.position.map({p: i for i, p in enumerate(POS)}).to_numpy()
        X = _features(te.assign(_l=line), r_t, p_t, lines_by_vote_used, abc, v, hist)
        d_g = te.group_code.map(g_def).fillna(g_def.mean()).to_numpy()
        d_s = 1 / (1 + np.exp(-(X[:, :5] @ w_swing)))
        d_f = 1 / (1 + np.exp(-(X @ w_full)))
        out = {}
        Pb = np.tile(base, (len(te), 1))
        for name, P in (("base rate (always-For, probabilistic)", Pb),
                        ("group line", _probs(line, d_g, ab)),
                        ("swing", _probs(line, d_s, ab)),
                        ("swing+ideal", _probs(line, d_f, ab))):
            P = np.where(has[:, None], P, Pb)  # no line known -> base rate
            P = P / P.sum(1, keepdims=True)
            ll = -np.log(P[np.arange(len(y)), y])
            out[name] = {"log_loss": round(float(ll.mean()), 4),
                         "accuracy": round(float((P.argmax(1) == y).mean()), 4)}
        out["_d"] = d_f
        return out

    res = {"split": split, "contested_test_votes": len(test_votes),
           "contested_share_of_all_test_votes": round(len(con - train) / max(1, len(set(v.index) - train)), 3),
           "mep_pairs": len(te), "weights_swing+ideal": w_full.round(3).tolist()}
    o = mep_scores(te, lines_by_vote)
    d_full = o.pop("_d")
    res["mep_level_oracle_lines"] = o

    # committee-lines (ex-ante) subset
    c = C.records()
    cl = {}
    for vid in test_votes:
        pr = v.at[vid, "procedure_reference"]
        # a committee's final vote is a stance on the whole text: it says nothing about the
        # direction of a single amendment, so it is only used for final (main) plenary votes
        if v.at[vid, "is_main"] and isinstance(pr, str) and pr in set(c.procedure):
            got = C.committee_lines(c, pr, v.at[vid, "date"])
            if got is not None:
                cl[vid] = got[0]
    if cl:
        sub = te[te.vote_id.isin(set(cl))]
        ab_sub = ab[te.vote_id.isin(set(cl)).to_numpy()]
        ab_keep = ab
        ab = ab_sub
        res["committee_subset_votes"] = len(cl)
        o_c = mep_scores(sub, cl); o_c.pop("_d")
        o_o = mep_scores(sub, {k: lines_by_vote[k] for k in cl}); o_o.pop("_d")
        res["mep_level_committee_lines"] = o_c
        res["mep_level_same_votes_oracle_lines"] = o_o
        ab = ab_keep

    # vote level
    rows = []
    teidx = te.set_index("member_id", drop=False)
    for vid in test_votes:
        x = mv[mv.vote_id == vid].set_index("member_id")
        lines = lines_by_vote.get(vid, pd.Series()).to_dict()
        ni = x[x.group_code.isin(htv.NO_LINE_GROUPS) & x.voted]
        lines["NI"] = ni.position.mode()[0] if len(ni) else "ABSTENTION"
        roster = x[["group_code", "national_party_id"]]
        t = outcome.mep_table(rates=r_t, roster=roster)
        t["p_defect"] = t.p_defect.where(~t.group_code.eq("NI"), ni_dev)
        maj = v.at[vid, "majority_type"]
        p_sw = outcome.simulate(lines, t, maj, n_sims, seed=int(vid) % 9999)["p_adopted"]
        sel = (te.vote_id == vid).to_numpy()
        t2 = t.copy()
        dd = pd.Series(d_full[sel], index=te.member_id[sel].to_numpy())
        t2["p_defect"] = dd.reindex(t2.index).fillna(t2.p_defect)
        p_full = outcome.simulate(lines, t2, maj, n_sims, seed=int(vid) % 9999)["p_adopted"]
        seats = x.group_code.map(lines)
        sc = float(np.clip(((seats == "FOR").sum() > (seats == "AGAINST").sum()), .03, .97))
        row = {"vote_id": vid, "y": int(v.at[vid, "result"] == "ADOPTED"),
               "seat count": sc, "sim swing": p_sw, "sim swing+ideal": p_full}
        if vid in cl:
            lc = cl[vid].to_dict()
            lc.setdefault("NI", lines["NI"])
            row["sim committee lines"] = outcome.simulate(lc, t2, maj, n_sims, seed=1)["p_adopted"]
        rows.append(row)
    R = pd.DataFrame(rows)
    train_rate = float((v.loc[list(train & con)].result == "ADOPTED").mean())
    R["base rate"] = train_rate
    R["always adopted"] = 0.97

    def vl(sub, cols):
        y = sub.y.to_numpy()
        o = {}
        for col in cols:
            p = np.clip(sub[col].to_numpy(float), 1e-3, 1 - 1e-3)
            o[col] = {"log_loss": round(float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean()), 4),
                      "brier": round(float(((p - y) ** 2).mean()), 4),
                      "accuracy": round(float(((p > .5) == y).mean()), 3)}
        return o
    cols = ["base rate", "always adopted", "seat count", "sim swing", "sim swing+ideal"]
    res["vote_level_oracle_lines"] = {"n": len(R), "adopted_share": round(R.y.mean(), 3),
                                      **vl(R, cols)}
    if "sim committee lines" in R:
        s = R.dropna(subset=["sim committee lines"])
        res["vote_level_committee_subset"] = {"n": len(s), **vl(s, cols + ["sim committee lines"])}
    res["_votes"] = R
    return res
