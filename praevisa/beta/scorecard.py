"""Scorecard (letter deliverable 5): time-stamped calls vs recorded results.

Forecast file (JSON):
{
  "file": "2026/0068(COD)", "created_at": "2027-03-08T10:00:00+01:00",
  "calls": [
    {"label": "Rejection amendment", "p_adopted": 0.15,
     "htv_vote_id": 201234}                       # once known; or
    {"label": "...", "p_adopted": 0.6,
     "match": {"procedure": "2026/0068(COD)", "date": "2027-03-10", "description": "Am 412"}}
  ]
}

A call whose vote was not taken by roll call cannot be graded from HowTheyVote; record the
outcome by hand under "actual" (1 adopted / 0 rejected) and it is scored on outcome only.
Baselines: "always adopted", and 0.5. A call set that does not beat both has shown no skill.
"""
from __future__ import annotations

import difflib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import htv


def _resolve(call: dict, v: pd.DataFrame) -> int | None:
    if call.get("htv_vote_id"):
        return int(call["htv_vote_id"])
    m = call.get("match")
    if not m:
        return None
    c = v
    if m.get("procedure"):
        c = c[c.procedure_reference == m["procedure"]]
    if m.get("date"):
        c = c[c.date == m["date"]]
    if m.get("description"):
        c = c[c.description.fillna("").str.contains(m["description"], regex=False)]
    return int(c.index[0]) if len(c) == 1 else None


def score(forecast_path: str | Path) -> dict:
    fc = json.loads(Path(forecast_path).read_text())
    v = htv.votes()
    rows = []
    for c in fc["calls"]:
        vid = _resolve(c, v)
        actual = c.get("actual")
        src = "manual"
        if vid is not None and vid in v.index:
            actual = int(v.at[vid, "result"] == "ADOPTED")
            src = "roll call"
            if fc.get("created_at") and v.at[vid, "timestamp"] <= fc["created_at"][:19].replace("T", " "):
                src = "INVALID: call made after vote"
        rows.append({"label": c["label"], "p": c["p_adopted"], "vote_id": vid,
                     "actual": actual, "source": src})
    r = pd.DataFrame(rows)
    g = r[r.actual.notna() & ~r.source.str.startswith("INVALID")].copy()
    out = {"file": fc.get("file"), "created_at": fc.get("created_at"),
           "n_calls": len(r), "n_graded": len(g), "export": htv.export_timestamp()}
    if len(g):
        y, p = g.actual.astype(float).to_numpy(), g.p.astype(float).to_numpy()
        pc = np.clip(p, 1e-3, 1 - 1e-3)
        out.update({
            "correct": int(((p > .5) == (y == 1)).sum()),
            "brier": round(float(((p - y) ** 2).mean()), 4),
            "log_loss": round(float(-(y * np.log(pc) + (1 - y) * np.log(1 - pc)).mean()), 4),
            "brier_always_adopted": round(float(((1 - y) ** 2).mean()), 4),
            "brier_coin": 0.25,
        })
        out["beats_baselines"] = out["brier"] < min(out["brier_always_adopted"], 0.25)
    out["calls"] = r.to_dict("records")
    return out


def grade_llm_repo(repo: str | Path, min_title_match: float = 0.8) -> pd.DataFrame:
    """Grade a monthly per-MEP prediction repo (e.g. praevisa-git/Octobre2026-Predictions).

    Compares per-MEP accuracy to two baselines: every MEP votes FOR, and every MEP follows
    their group's actual line (an oracle ceiling, not a forecast).
    """
    repo = Path(repo)
    v = htv.votes()
    mv = htv.member_votes()
    S = pd.read_csv(repo / "predicted_votes_summary.csv")
    rows = []
    for _, r in S.iterrows():
        d = r.vote_id[7:17]
        c = v[(v.date == d) & v.is_main]
        if c.empty:
            continue
        sc = c.display_title.fillna("").map(
            lambda t: difflib.SequenceMatcher(None, t.lower(), r.title.lower()).ratio())
        if sc.max() < min_title_match:
            rows.append({"vote": r.vote_id, "title": r.title[:60], "status": "unmatched"})
            continue
        best = c.loc[sc.idxmax()]
        pred = next(repo.joinpath(r.vote_id).glob("*.csv"))
        p = pd.read_csv(pred)
        a = mv[(mv.vote_id == best.id) & mv.voted]
        m = p.merge(a, left_on="mep_id", right_on="member_id")
        pp = m.predicted_position.str.upper().replace({"ABSTAIN": "ABSTENTION"})
        rows.append({"vote": r.vote_id, "title": r.title[:60], "status": "graded",
                     "htv_vote_id": int(best.id), "n_meps": len(m),
                     "outcome_correct": (r.predicted_outcome == "Pass") == (best.result == "ADOPTED"),
                     "acc_model": round(float((pp == m.position).mean()), 3),
                     "acc_all_for": round(float((m.position == "FOR").mean()), 3),
                     "acc_group_line_oracle": round(float((m.group_line == m.position).mean()), 3)})
    return pd.DataFrame(rows)
