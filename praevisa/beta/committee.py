"""Committee roll-call signal: the committee vote on the same file as a predictor of plenary.

Source: the repo's committee_corpus_*.json (named committee roll calls parsed from the
committee RCV PDFs; accumulating, since the EP page is a rolling window). Each record gives
every committee member's vote by group. From it we take, per procedure, the latest committee
vote before a plenary vote and derive (a) each group's committee line, used as the stance
input for plenary forecasts, and (b) named MEPs' own committee votes.
"""
from __future__ import annotations

import glob
import json
import re
import unicodedata

import pandas as pd

from . import htv

GROUP_MAP = {"PPE": "EPP", "EPP": "EPP", "S&D": "SD", "Renew": "RENEW", "PfE": "PFE",
             "ECR": "ECR", "Verts/ALE": "GREEN_EFA", "The Left": "GUE_NGL", "ESN": "ESN",
             "NI": "NI"}
CHOICE = {"+": "FOR", "-": "AGAINST", "0": "ABSTENTION"}
FINAL = re.compile(r"adoption of (draft )?(report|recommendation|motion)|final vote|"
                   r"provisional agreement|interinstitutional negoti", re.I)


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z ]", "", s).strip()


MONTHS = {m: i + 1 for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september",
     "october", "november", "december"])}


def vote_date(rec: dict) -> str | None:
    """Date of a committee vote, read from the source PDF's URL or the record title."""
    from urllib.parse import unquote
    src = unquote(rec.get("source", ""))
    for pat, order in ((r"(20\d{2})-?(\d{2})-?(\d{2})", "ymd"),
                       (r"(\d{1,2})[._](\d{1,2})[._](\d{2,4})", "dmy")):
        for m in re.finditer(pat, src.rsplit("/", 1)[-1]):
            a, b, c = m.groups()
            y, mo, d = (a, b, c) if order == "ymd" else (c, b, a)
            y = "20" + y if len(y) == 2 else y
            if 1 <= int(mo) <= 12 and 1 <= int(d) <= 31 and y.startswith("20"):
                return f"{y}-{int(mo):02d}-{int(d):02d}"
    text = src.rsplit("/", 1)[-1] + " " + (rec.get("title") or "")
    m = re.search(r"(\d{1,2})\s+(" + "|".join(MONTHS) + r")\s+(20\d{2})", text, re.I)
    if m:
        return f"{m.group(3)}-{MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"
    return None


def records() -> pd.DataFrame:
    rows = []
    for f in sorted(glob.glob(str(htv.REPO_ROOT / "committee_corpus_*.json"))):
        for r in json.load(open(f))["records"]:
            date = vote_date(r)
            if not date or r.get("secret") or not r.get("procedure"):
                continue
            for v in r["votes"]:
                if v["choice"] not in CHOICE:
                    continue
                rows.append({"committee": r["committee"], "procedure": r["procedure"],
                             "date": date, "subject": r["subject"],
                             "final": bool(FINAL.search(r["subject"] or "")),
                             "rec": f"{r['committee']}|{r['source']}|{r['subject']}",
                             "group_code": GROUP_MAP.get(v["group"], v["group"]),
                             "mep": v["mep"], "position": CHOICE[v["choice"]]})
    c = pd.DataFrame(rows)
    # attach HTV member ids by normalised full name
    m = htv.members()
    key = (m.first_name.fillna("") + " " + m.last_name.fillna("")).map(_norm)
    ids = pd.Series(m.index, index=key).groupby(level=0).first()
    c["member_id"] = c.mep.map(_norm).map(ids)
    return c


def committee_lines(c: pd.DataFrame, procedure: str, before: str) -> tuple[pd.Series, str] | None:
    """Group lines from the latest final-type committee vote on ``procedure`` before ``before``."""
    x = c[(c.procedure == procedure) & (c.date < before) & c.final]
    if x.empty:
        return None
    last = x.sort_values("date").rec.iloc[-1]
    y = x[x.rec == last]
    lines = y.groupby("group_code").position.agg(lambda s: s.value_counts().idxmax())
    return lines, last
