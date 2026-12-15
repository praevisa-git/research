"""Praevisa beta engine: the toolkit behind the Orgalim beta-partner deliverables.

Modules map to the letter of intent's five deliverables:

- ``dossier``   (1) file tracker: every plenary roll call on a procedure, split by group,
                    plus the analyst's amendment/position mapping.
- ``swing``     (2) swing-MEP map: each MEP's record of leaving the group line, overall
                    and in the file's policy area, smoothed and validated out of sample.
- ``outcome``   (4) key-vote forecasts: group stances (analyst input) -> P(adopted) by
                    Monte Carlo over named MEPs' turnout and defection.
- ``scorecard`` (5) forecasts vs roll-call results: Brier/log loss against baselines.

Text scenarios (3) stay in ``praevisa.flip`` and are illustrative only.

Data: the HowTheyVote.eu CSV export (plenary roll calls only; committee votes are not in it).
"""
