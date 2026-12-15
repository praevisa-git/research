"""Ex-ante prediction: P(adopted) and each group's position, from what is public before the vote.

No analyst input, no information from the vote itself. Features (all on the published voting
list or in earlier records):
  - vote kind from the description: final vote, amendment, part of the committee text
    (paragraph/recital/article put to a separate or split vote), other
  - amendment details: number of identical amendments tabled together ("Am 1 = 2 = 7"),
    split amendment ("/2"), the amendment's number relative to the largest number on the
    same file that day (low numbers are usually the committee's own amendments)
  - procedure type (COD, INI, RSP, ...), responsible committee, majority required
  - the file's history: share of its roll calls adopted on earlier dates, and each group's
    line on the file's earlier-date votes
  - the committee's final roll call on the same file (corpus), for final plenary votes

Group positions: one multinomial logistic model per group over the same features plus the
group's own earlier line on the file. P(adopted) is modelled directly (a logistic model): the
direct model keeps the correlation between groups that independent group draws would lose.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from . import committee as C, htv, swing

KINDS = ["final", "amendment", "text_part", "other"]
GROUPS = ["EPP", "SD", "PFE", "ECR", "RENEW", "GREEN_EFA", "GUE_NGL", "ESN"]
POS = ["FOR", "AGAINST", "ABSTENTION"]


def kind(desc: str, main: bool) -> str:
    if main:
        return "final"
    if re.search(r"\bAm\b|Amendement", desc):
        return "amendment"
    if re.search(r"^(§|Considérant|Article|Annexe|Visa|Après|Avant|Citation|Recommandation)", desc):
        return "text_part"
    return "other"


def features(v: pd.DataFrame, mv: pd.DataFrame) -> pd.DataFrame:
    v = v.copy()
    d = v.description.fillna("")
    v["kind"] = [kind(s, m) for s, m in zip(d, v.is_main)]
    v["n_identical"] = d.str.extract(r"Am ([\d=\s]+)")[0].fillna("").str.count("=")
    v["split"] = d.str.contains(r"/\d+\s*$").astype(int)
    v["am_no"] = pd.to_numeric(d.str.extract(r"Am (\d+)")[0], errors="coerce")
    mx = v.groupby(["procedure_reference", "date"]).am_no.transform("max")
    v["am_rel"] = (v.am_no / mx).fillna(0)
    v["adds_text"] = d.str.contains(r"^Après|^Avant").astype(int)
    v["abs_majority"] = (v.majority_type.fillna("") != "MAJORITY_OF_VOTES_CAST").astype(int) * \
        v.majority_type.notna().astype(int)
    # file history: earlier-date roll calls on the same procedure
    v = v.sort_values("timestamp")
    adopted = (v.result == "ADOPTED").astype(float)
    hist_rate, hist_n = [], []
    by_proc: dict[str, list] = {}
    for vid, pr, dt, a in zip(v.index, v.procedure_reference, v.date, adopted):
        past = [x for x in by_proc.get(pr, []) if x[0] < dt] if isinstance(pr, str) else []
        hist_n.append(len(past))
        hist_rate.append(np.mean([x[1] for x in past]) if past else np.nan)
        if isinstance(pr, str):
            by_proc.setdefault(pr, []).append((dt, a))
    v["hist_n"] = hist_n
    v["hist_rate"] = hist_rate
    return v


def group_history(v: pd.DataFrame, mv: pd.DataFrame) -> pd.DataFrame:
    """For each vote and group: share FOR among the group's lines on the file's earlier-date votes."""
    lines = (mv.dropna(subset=["group_line"]).drop_duplicates(["vote_id", "group_code"])
             [["vote_id", "group_code", "group_line"]])
    lines = lines.join(v[["procedure_reference", "date"]], on="vote_id")
    lines["for"] = (lines.group_line == "FOR").astype(float)
    out = {}
    for (pr, g), t in lines.dropna(subset=["procedure_reference"]).groupby(
            ["procedure_reference", "group_code"]):
        t = t.sort_values("date")
        dates = t.date.to_numpy()
        cum = np.cumsum(t["for"].to_numpy())
        for i, (vid, dt) in enumerate(zip(t.vote_id, dates)):
            k = np.searchsorted(dates, dt, side="left")  # strictly earlier dates
            if k:
                out[(vid, g)] = cum[k - 1] / k
    return pd.Series(out, name="g_hist_for")


def design(v: pd.DataFrame, committees: list[str], ptypes: list[str]) -> np.ndarray:
    cols = [np.ones(len(v))]
    cols += [(v.kind == k).to_numpy(float) for k in KINDS[1:]]
    cols += [v.n_identical.clip(upper=3).to_numpy(float), v.split.to_numpy(float),
             v.am_rel.to_numpy(float), v.adds_text.to_numpy(float), v.abs_majority.to_numpy(float),
             np.log1p(v.hist_n.to_numpy(float)),
             np.nan_to_num(v.hist_rate.to_numpy(float) - 0.5)]
    cols += [(v.procedure_type == p).to_numpy(float) for p in ptypes]
    cc = v.committee_code.fillna("")
    cols += [cc.str.contains(c).to_numpy(float) for c in committees]
    return np.column_stack(cols)


def _ll(p, y):
    p = np.clip(p, 1e-3, 1 - 1e-3)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


def run(split: str = "2026-03-01") -> dict:
    from . import evaluate
    v0, mv = htv.votes(), htv.member_votes()
    v = features(v0[v0.result.isin(["ADOPTED", "REJECTED"])], mv)
    con = evaluate.contested_ids(v0, mv)
    tr, te = v[v.date < split], v[v.date >= split]
    committees = [c for c, n in tr.committee_code.fillna("").str.split("|").explode()
                  .value_counts().items() if c and n >= 50]
    ptypes = [p for p, n in tr.procedure_type.value_counts().items() if n >= 50]
    Xtr, Xte = design(tr, committees, ptypes), design(te, committees, ptypes)
    ytr, yte = (tr.result == "ADOPTED").to_numpy(float), (te.result == "ADOPTED").to_numpy(float)
    w = swing.fit_logistic(Xtr, ytr, l2=1.0)
    p_model = 1 / (1 + np.exp(-(Xte @ w)))
    kind_rate = tr.groupby("kind").result.apply(lambda s: (s == "ADOPTED").mean())
    p_kind = te.kind.map(kind_rate).to_numpy(float)
    preds = {"always adopted": np.full(len(te), 0.97), "base rate": np.full(len(te), ytr.mean()),
             "vote kind only": p_kind, "ex-ante model": p_model}
    # committee final vote, where available, as an override for final votes
    c = C.records()
    p_comm = p_model.copy()
    has_c = np.zeros(len(te), bool)
    procs = set(c.procedure)
    for i, (vid, r) in enumerate(te.iterrows()):
        if r.kind == "final" and r.procedure_reference in procs:
            got = C.committee_lines(c, r.procedure_reference, r.date)
            if got is not None:
                rec = c[c.rec == got[1]]
                share_for = (rec.position == "FOR").mean()
                p_comm[i] = float(np.clip(share_for, .03, .97))
                has_c[i] = True
    preds["ex-ante model + committee vote"] = p_comm
    out = {"split": split, "train_votes": len(tr), "weights": dict(zip(
        ["const"] + [f"kind={k}" for k in KINDS[1:]] + ["n_identical", "split", "am_rel",
         "adds_text", "abs_majority", "log_hist_n", "hist_rate"] + [f"pt={p}" for p in ptypes]
        + [f"c={c}" for c in committees], w.round(2).tolist()))}
    masks = {"all test votes": np.ones(len(te), bool),
             "contested test votes": te.index.isin(con),
             "contested amendments": te.index.isin(con) & (te.kind == "amendment").to_numpy(),
             "contested text parts": te.index.isin(con) & (te.kind == "text_part").to_numpy(),
             "contested final votes": te.index.isin(con) & (te.kind == "final").to_numpy()}
    for name, m in masks.items():
        out[name] = {"n": int(m.sum()), "adopted_share": round(float(yte[m].mean()), 3)}
        for pn, p in preds.items():
            out[name][pn] = {"log_loss": round(_ll(p[m], yte[m]), 4),
                             "brier": round(float(((p[m] - yte[m]) ** 2).mean()), 4),
                             "accuracy": round(float(((p[m] > .5) == yte[m]).mean()), 3)}
    out["_te"] = te.assign(p_model=p_model, p_kind=p_kind, y=yte)
    return out


AUTHORS_CACHE = htv.CACHE / "amendment_authors.json"


def fetch_authors(sleep: float = 0.15) -> dict:
    """Who tabled each amendment, from the HowTheyVote API (not in their bulk export).

    The tabling group is printed on the amendment documents before the vote, so it is an
    ex-ante fact. One request per final vote: its ``related`` list carries the file's
    amendment votes with ``amendment_authors``. Cached; only missing final votes are fetched.
    """
    import json
    import time
    import urllib.request
    cache = json.loads(AUTHORS_CACHE.read_text()) if AUTHORS_CACHE.exists() else {}
    done = set(cache.get("_fetched_main", []))
    v = htv.votes()
    for vid in v[v.is_main].index:
        if str(vid) in done:
            continue
        try:
            with urllib.request.urlopen(f"https://howtheyvote.eu/api/votes/{vid}", timeout=30) as r:
                d = json.loads(r.read())
        except Exception:  # noqa: BLE001 - keep going; retried on the next call
            continue
        for x in [d] + d.get("related", []):
            if x.get("amendment_authors") is not None:
                cache[str(x["id"])] = x["amendment_authors"]
        done.add(str(vid))
        time.sleep(sleep)
    cache["_fetched_main"] = sorted(done)
    AUTHORS_CACHE.write_text(json.dumps(cache))
    return cache


def author_table(v: pd.DataFrame) -> pd.DataFrame:
    """Per vote: author types and tabling groups (from the API cache)."""
    import json
    c = json.loads(AUTHORS_CACHE.read_text()) if AUTHORS_CACHE.exists() else {}
    rows = []
    for vid in v.index:
        a = c.get(str(vid))
        types = {x["type"] for x in a} if a else set()
        groups = sorted({x["group"]["code"] for x in a or [] if x.get("group")})
        rows.append({"vote_id": vid, "known": a is not None, "types": types, "groups": groups})
    return pd.DataFrame(rows).set_index("vote_id")


def coalition_matrix(train_ids: set, mv: pd.DataFrame, at: pd.DataFrame) -> pd.DataFrame:
    """P(group g's line is FOR | amendment tabled by group a), from training votes only."""
    lines = (mv[mv.vote_id.isin(train_ids)].dropna(subset=["group_line"])
             .drop_duplicates(["vote_id", "group_code"]).set_index(["vote_id", "group_code"])
             .group_line)
    rows = []
    for vid, r in at.loc[at.index.isin(train_ids)].iterrows():
        if "GROUP" not in r.types:
            continue
        for a in r.groups:
            for g in GROUPS:
                ln = lines.get((vid, g))
                if ln is not None:
                    rows.append((a, g, ln == "FOR"))
    t = pd.DataFrame(rows, columns=["author", "group", "for"])
    # shrink towards the group's overall FOR rate on group-tabled amendments (10 pseudo-votes)
    base = t.groupby("group")["for"].mean()
    agg = t.groupby(["author", "group"])["for"].agg(["sum", "size"]).reset_index()
    agg["p"] = (agg["sum"] + 10 * agg.group.map(base)) / (agg["size"] + 10)
    return agg.pivot(index="author", columns="group", values="p")


def author_features(v: pd.DataFrame, at: pd.DataFrame, M: pd.DataFrame,
                    seats: pd.Series) -> np.ndarray:
    """Columns: committee-tabled, members-tabled, original-text, tabler seat share,
    expected FOR seat share from the coalition matrix (minus 0.5), unknown author."""
    a = at.reindex(v.index)
    known = a.known.fillna(False).to_numpy(bool)
    types = a.types.apply(lambda s: s if isinstance(s, set) else set())
    groups = a.groups.apply(lambda s: s if isinstance(s, list) else [])
    total = seats.sum()
    tab_share, exp_for = np.zeros(len(v)), np.zeros(len(v))
    for i, gs in enumerate(groups):
        if not gs:
            continue
        tab_share[i] = sum(seats.get(g, 0) for g in gs) / total
        e = 0.0
        for g in GROUPS:
            if g in gs:
                p = 1.0
            else:
                p = np.mean([M.at[x, g] for x in gs if x in M.index and g in M.columns] or [0.3])
            e += seats.get(g, 0) * p
        exp_for[i] = e / total - 0.5
    return np.column_stack([
        types.apply(lambda s: "COMMITTEE" in s or "RAPPORTEUR" in s).to_numpy(float),
        types.apply(lambda s: "MEMBERS" in s).to_numpy(float),
        types.apply(lambda s: "ORIGINAL_TEXT" in s).to_numpy(float),
        tab_share, exp_for, (~known).astype(float)])


def run_with_authors(split: str = "2026-03-01") -> dict:
    """Same evaluation as ``run``, adding who tabled each amendment."""
    from . import evaluate
    v0, mv = htv.votes(), htv.member_votes()
    v = features(v0[v0.result.isin(["ADOPTED", "REJECTED"])], mv)
    con = evaluate.contested_ids(v0, mv)
    at = author_table(v)
    tr, te = v[v.date < split], v[v.date >= split]
    M = coalition_matrix(set(tr.index), mv, at)
    seats = htv.current_roster(on=tr.date.max()).group_code.value_counts()
    committees = [c for c, n in tr.committee_code.fillna("").str.split("|").explode()
                  .value_counts().items() if c and n >= 50]
    ptypes = [p for p, n in tr.procedure_type.value_counts().items() if n >= 50]
    Xtr = np.column_stack([design(tr, committees, ptypes), author_features(tr, at, M, seats)])
    Xte = np.column_stack([design(te, committees, ptypes), author_features(te, at, M, seats)])
    ytr, yte = (tr.result == "ADOPTED").to_numpy(float), (te.result == "ADOPTED").to_numpy(float)
    nb = design(tr, committees, ptypes).shape[1]
    w0 = swing.fit_logistic(Xtr[:, :nb], ytr, l2=1.0)
    w1 = swing.fit_logistic(Xtr, ytr, l2=1.0)
    kind_rate = tr.groupby("kind").result.apply(lambda s: (s == "ADOPTED").mean())
    preds = {"always adopted": np.full(len(te), 0.97),
             "base rate": np.full(len(te), ytr.mean()),
             "vote kind only": te.kind.map(kind_rate).to_numpy(float),
             "ex-ante, no authors": 1 / (1 + np.exp(-(Xte[:, :nb] @ w0))),
             "ex-ante + tabling group": 1 / (1 + np.exp(-(Xte @ w1)))}
    out = {"split": split, "test_votes_with_author_data": int(at.reindex(te.index).known.sum()),
           "author_weights": dict(zip(["committee_tabled", "members_tabled", "original_text",
                                        "tabler_seat_share", "expected_for_share", "author_unknown"],
                                       w1[nb:].round(2).tolist()))}
    masks = {"all test votes": np.ones(len(te), bool),
             "contested test votes": te.index.isin(con),
             "contested amendments": te.index.isin(con) & (te.kind == "amendment").to_numpy(),
             "contested text parts": te.index.isin(con) & (te.kind == "text_part").to_numpy(),
             "contested final votes": te.index.isin(con) & (te.kind == "final").to_numpy()}
    for name, m in masks.items():
        out[name] = {"n": int(m.sum()), "adopted_share": round(float(yte[m].mean()), 3)}
        for pn, p in preds.items():
            out[name][pn] = {"log_loss": round(_ll(p[m], yte[m]), 4),
                             "brier": round(float(((p[m] - yte[m]) ** 2).mean()), 4),
                             "accuracy": round(float(((p[m] > .5) == yte[m]).mean()), 3)}
    # calibration of the best model on contested votes
    p = preds["ex-ante + tabling group"][masks["contested test votes"]]
    y = yte[masks["contested test votes"]]
    bins = pd.cut(p, [0, .1, .3, .5, .7, .9, 1], include_lowest=True)
    out["calibration_contested"] = (pd.DataFrame({"b": bins, "p": p, "y": y})
                                    .groupby("b", observed=True).agg(n=("y", "size"),
                                    mean_p=("p", "mean"), freq=("y", "mean")).round(3)
                                    .reset_index().astype({"b": str}).to_dict("records"))
    out["coalition_matrix"] = M.round(2)
    out["_te"] = te.assign(p=preds["ex-ante + tabling group"], y=yte)
    return out


def predict_upcoming(path: str) -> pd.DataFrame:
    """Forecast votes that have not happened yet, from the published voting list.

    CSV columns: label, description (as on the voting list, e.g. "Après le § 7 - Am 4"),
    procedure_reference, procedure_type (COD/INI/...), committee_code (e.g. "ITRE|IMCO"),
    is_main (true/false), majority_type (default MAJORITY_OF_VOTES_CAST), date (YYYY-MM-DD),
    authors: "GROUP:PFE|GROUP:ECR", "COMMITTEE", "MEMBERS", "ORIGINAL_TEXT" or blank.
    Fitted on every roll call in the export. Output: P(adopted) and each group's P(FOR).
    """
    up = pd.read_csv(path)
    v0, mv = htv.votes(), htv.member_votes()
    hist = v0[v0.result.isin(["ADOPTED", "REJECTED"])]
    at_h = author_table(hist)
    n = len(up)
    new = pd.DataFrame({
        "id": -np.arange(1, n + 1), "timestamp": up.date.astype(str) + " 23:59:59",
        "description": up.description, "is_main": up.is_main.astype(str).str.lower() == "true",
        "procedure_reference": up.procedure_reference, "procedure_type": up.procedure_type,
        "committee_code": up.committee_code, "majority_type":
            up.get("majority_type", pd.Series(["MAJORITY_OF_VOTES_CAST"] * n)).fillna(
                "MAJORITY_OF_VOTES_CAST"),
        "result": None, "date": up.date.astype(str)}).set_index("id", drop=False)
    allv = features(pd.concat([hist, new]), mv)
    tr, te = allv[allv.result.notna()], allv.loc[new.index]
    at_new = pd.DataFrame({"known": True, "types": [
        {x.split(":")[0] for x in str(a).split("|")} if isinstance(a, str) and a else set()
        for a in up.authors], "groups": [
        sorted({x.split(":")[1] for x in str(a).split("|") if x.startswith("GROUP:")})
        if isinstance(a, str) else [] for a in up.authors]}, index=new.index)
    at = pd.concat([at_h, at_new])
    M = coalition_matrix(set(tr.index), mv, at)
    seats = htv.current_roster().group_code.value_counts()
    committees = [c for c, k in tr.committee_code.fillna("").str.split("|").explode()
                  .value_counts().items() if c and k >= 50]
    ptypes = [p for p, k in tr.procedure_type.value_counts().items() if k >= 50]
    Xtr = np.column_stack([design(tr, committees, ptypes), author_features(tr, at, M, seats)])
    Xte = np.column_stack([design(te, committees, ptypes), author_features(te, at, M, seats)])
    w = swing.fit_logistic(Xtr, (tr.result == "ADOPTED").to_numpy(float), l2=1.0)
    out = up[["label", "description"]].copy()
    out["p_adopted"] = (1 / (1 + np.exp(-(Xte @ w)))).round(3)
    for g in GROUPS:
        out[f"p_for_{g}"] = [
            (1.0 if g in gs else round(float(np.mean([M.at[a, g] for a in gs if a in M.index])), 2))
            if gs else np.nan for gs in at_new.groups]
    out["export"] = htv.export_timestamp()
    return out
