"""Load the HowTheyVote.eu bulk export and derive group lines.

The export is fetched from the GitHub release assets (stable links), which are reachable
where howtheyvote.eu itself is not. Files are cached under data/htv_export/.
"""
from __future__ import annotations

import functools
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
CACHE = REPO_ROOT / "data" / "htv_export"
BASE_URL = "https://github.com/HowTheyVote/data/releases/latest/download/"
FILES = [
    "last_updated.txt", "votes.csv.gz", "member_votes.csv.gz", "members.csv.gz",
    "groups.csv.gz", "group_memberships.csv.gz", "responsible_committee_votes.csv.gz",
    "oeil_subject_votes.csv.gz", "oeil_subjects.csv.gz", "committees.csv.gz",
]
TERM10_START = "2024-07-16"
CAST = ("FOR", "AGAINST", "ABSTENTION")
# Groups whose members do not share a line: no group line is computed for them.
NO_LINE_GROUPS = {"NI"}


def fetch(force: bool = False) -> str:
    """Download the latest export into the cache. Returns the export timestamp."""
    CACHE.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        dest = CACHE / name
        if dest.exists() and not force:
            continue
        with urllib.request.urlopen(BASE_URL + name) as r, open(dest, "wb") as f:
            f.write(r.read())
    return export_timestamp()


def export_timestamp() -> str:
    p = CACHE / "last_updated.txt"
    return p.read_text().strip() if p.exists() else "unknown"


def _read(name: str, **kw) -> pd.DataFrame:
    path = CACHE / name
    if not path.exists():
        fetch()
    return pd.read_csv(path, low_memory=False, **kw)


@functools.cache
def votes(since: str = TERM10_START) -> pd.DataFrame:
    v = _read("votes.csv.gz")
    v = v[v.timestamp >= since].copy()
    v["date"] = v.timestamp.str[:10]
    v["is_main"] = v.is_main.astype(str) == "True"
    rc = _read("responsible_committee_votes.csv.gz")
    v = v.merge(rc.groupby("vote_id").committee_code.agg(lambda s: "|".join(sorted(set(s)))),
                left_on="id", right_index=True, how="left")
    return v.set_index("id", drop=False)


@functools.cache
def member_votes(since: str = TERM10_START) -> pd.DataFrame:
    ids = set(votes(since).index)
    chunks = []
    for ch in pd.read_csv(CACHE / "member_votes.csv.gz", chunksize=2_000_000,
                          usecols=["vote_id", "member_id", "position", "country_code",
                                   "group_code", "national_party_id",
                                   "national_party_short_label"]):
        chunks.append(ch[ch.vote_id.isin(ids)])
    mv = pd.concat(chunks, ignore_index=True)
    return add_group_line(mv)


@functools.cache
def members() -> pd.DataFrame:
    m = _read("members.csv.gz").set_index("id")
    m["name"] = m.first_name.str.strip() + " " + m.last_name.str.strip()
    return m


def add_group_line(mv: pd.DataFrame) -> pd.DataFrame:
    """Add each vote's group line (plurality of cast votes in the MEP's group) and defection flag.

    ``defected`` is True when the MEP cast a vote that differs from the group line, NaN when
    the MEP did not cast a vote or the group has no line (NI).
    """
    cast = mv[mv.position.isin(CAST)]
    counts = cast.groupby(["vote_id", "group_code", "position"]).size().unstack(fill_value=0)
    line = counts.idxmax(axis=1).rename("group_line")
    share = (counts.max(axis=1) / counts.sum(axis=1)).rename("group_cohesion")
    mv = mv.join(line, on=["vote_id", "group_code"]).join(share, on=["vote_id", "group_code"])
    mv.loc[mv.group_code.isin(NO_LINE_GROUPS), "group_line"] = np.nan
    voted = mv.position.isin(CAST) & mv.group_line.notna()
    mv["voted"] = mv.position.isin(CAST)
    mv["defected"] = np.where(voted, (mv.position != mv.group_line).astype(float), np.nan)
    return mv


def current_roster(on: str | None = None) -> pd.DataFrame:
    """MEPs in office at the latest vote (or on date ``on``), with group and country."""
    mv = member_votes()
    v = votes()
    last = v[v.date <= on].date.max() if on else v.date.max()
    ids = v[v.date == last].index
    r = (mv[mv.vote_id.isin(ids)]
         .drop_duplicates("member_id", keep="last")
         .set_index("member_id")[["group_code", "country_code", "national_party_short_label",
                                  "national_party_id"]])
    return r.join(members()[["name"]])
