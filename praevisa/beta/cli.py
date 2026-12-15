"""Command line for the beta deliverables.

  python -m praevisa.beta.cli fetch                       # refresh HowTheyVote export
  python -m praevisa.beta.cli swing --committees ITRE IMCO INTA [--members ids.csv] --out swing.csv
  python -m praevisa.beta.cli dossier --procedure "2026/0068(COD)" [--positions pos.csv] --out d.csv
  python -m praevisa.beta.cli forecast --stances stances.json --committees ITRE [--majority ...]
  python -m praevisa.beta.cli predict --votes voting_list.csv   # ex-ante, no analyst input
  python -m praevisa.beta.cli score --forecasts calls.json
  python -m praevisa.beta.cli validate                    # swing + outcome out-of-sample tests
  python -m praevisa.beta.cli grade-llm --repo ../Octobre2026-Predictions

stances.json: {"EPP": "FOR", "SD": {"FOR": 0.6, "AGAINST": 0.4}, "PFE": "AGAINST", ...,
               "NI": "AGAINST"}   (every group should be given; "*" sets a default)
"""
from __future__ import annotations

import argparse
import json
import sys

import pandas as pd

from . import dossier, htv, outcome, scorecard, swing


def main(argv=None):
    ap = argparse.ArgumentParser(prog="praevisa.beta")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fetch").add_argument("--force", action="store_true")
    s = sub.add_parser("swing")
    s.add_argument("--committees", nargs="+", required=True)
    s.add_argument("--members", help="CSV with a member_id column (e.g. committee members)")
    s.add_argument("--shortlist", type=int, default=20)
    s.add_argument("--out")
    d = sub.add_parser("dossier")
    d.add_argument("--procedure", required=True)
    d.add_argument("--positions")
    d.add_argument("--out")
    f = sub.add_parser("forecast")
    f.add_argument("--stances", required=True)
    f.add_argument("--committees", nargs="*")
    f.add_argument("--majority", default="MAJORITY_OF_VOTES_CAST")
    f.add_argument("--pivots", action="store_true")
    sc = sub.add_parser("score")
    sc.add_argument("--forecasts", required=True)
    pr = sub.add_parser("predict")
    pr.add_argument("--votes", required=True, help="voting-list CSV (see exante.predict_upcoming)")
    pr.add_argument("--out")
    sub.add_parser("validate")
    g = sub.add_parser("grade-llm")
    g.add_argument("--repo", required=True)
    a = ap.parse_args(argv)
    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 30)

    if a.cmd == "fetch":
        print(htv.fetch(force=a.force))
    elif a.cmd == "swing":
        ids = pd.read_csv(a.members).member_id.tolist() if a.members else None
        t = swing.swing_map(a.committees, ids, a.shortlist)
        _emit(t, a.out)
        dl = swing.delegations(a.committees)
        _emit(dl, a.out.replace(".csv", "_delegations.csv") if a.out else None)
    elif a.cmd == "dossier":
        _emit(dossier.tracker(a.procedure, a.positions), a.out)
    elif a.cmd == "forecast":
        st = json.load(open(a.stances))
        t = outcome.mep_table(a.committees)
        res = outcome.simulate(st, t, a.majority)
        res["export"] = htv.export_timestamp()
        print(json.dumps(res, indent=1))
        if a.pivots:
            print(outcome.pivots(st, t, a.majority).round(3).to_string(index=False))
    elif a.cmd == "score":
        print(json.dumps(scorecard.score(a.forecasts), indent=1, default=str))
    elif a.cmd == "predict":
        from . import exante
        _emit(exante.predict_upcoming(a.votes), a.out)
    elif a.cmd == "validate":
        print(json.dumps(swing.validate(), indent=1))
        o = outcome.backtest()
        o.pop("_rows")
        print(json.dumps(o, indent=1, default=str))
    elif a.cmd == "grade-llm":
        r = scorecard.grade_llm_repo(a.repo)
        print(r.to_string(index=False))
        gr = r[r.status == "graded"]
        print(gr[["acc_model", "acc_all_for", "acc_group_line_oracle"]].mean().round(3).to_string())


def _emit(t: pd.DataFrame, out: str | None):
    if out:
        t.to_csv(out)
        print(f"wrote {len(t)} rows to {out}", file=sys.stderr)
    else:
        print(t.round(3).to_string())


if __name__ == "__main__":
    main()
