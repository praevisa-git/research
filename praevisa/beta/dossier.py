"""File tracker, factual part (letter deliverable 1).

Lists every plenary roll call on a procedure with each group's split and the delegations
that broke from their group. Committee compromise amendments are NOT in roll-call data:
they come from the committee voting lists and go in the analyst's positions CSV, whose rows
are merged in when they reference a roll call.

positions CSV columns: block, item, orgalim_position (support/oppose/neutral), note,
                       htv_vote_id (optional), description (optional, matched to roll calls)
"""
from __future__ import annotations

import pandas as pd

from . import htv

GROUP_ORDER = ["EPP", "SD", "PFE", "ECR", "RENEW", "GREEN_EFA", "GUE_NGL", "ESN", "NI"]


def roll_calls(procedure: str) -> pd.DataFrame:
    v = htv.votes()
    sel = v[v.procedure_reference == procedure].sort_values("timestamp")
    if sel.empty:
        return pd.DataFrame()
    mv = htv.member_votes()
    x = mv[mv.vote_id.isin(set(sel.index)) & mv.voted]
    split = (x.groupby(["vote_id", "group_code"]).position
             .agg(lambda s: f"{(s=='FOR').sum()}/{(s=='AGAINST').sum()}/{(s=='ABSTENTION').sum()}")
             .unstack())
    split = split[[g for g in GROUP_ORDER if g in split.columns]]
    # national delegations (>=3 voting) whose majority differs from their group line
    d = x[x.group_line.notna()]
    dm = d.groupby(["vote_id", "group_code", "country_code"]).agg(
        n=("position", "size"), line=("group_line", "first"),
        pos=("position", lambda s: s.mode()[0]))
    dm = dm[(dm.n >= 3) & (dm.pos != dm.line)].reset_index()
    breaks = dm.groupby("vote_id").apply(
        lambda t: "; ".join(f"{r.group_code}-{r.country_code} {r.pos.lower()} ({r.n})"
                            for r in t.itertuples()), include_groups=False).rename("delegation_breaks")
    out = sel[["date", "description", "amendment_number", "is_main", "result",
               "count_for", "count_against", "count_abstention"]].join(split).join(breaks)
    return out


def tracker(procedure: str, positions_csv: str | None = None) -> pd.DataFrame:
    rc = roll_calls(procedure)
    if positions_csv is None:
        return rc
    pos = pd.read_csv(positions_csv)
    if "htv_vote_id" in pos and pos.htv_vote_id.notna().any():
        rc = rc.join(pos.dropna(subset=["htv_vote_id"]).set_index("htv_vote_id")
                     [["block", "orgalim_position", "note"]])
    rc["orgalim_outcome"] = rc.apply(
        lambda r: _verdict(r.get("orgalim_position"), r.result), axis=1)
    return rc


def _verdict(position, result) -> str:
    if not isinstance(position, str):
        return ""
    want = {"support": "ADOPTED", "oppose": "REJECTED"}.get(position.lower())
    if want is None:
        return "n/a"
    return "won" if result == want else "lost"
