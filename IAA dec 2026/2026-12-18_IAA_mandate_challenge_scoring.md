# Scoring: plenary challenge to the IAA negotiating mandate

- Forecast scored: `2026-12-15_IAA_mandate_challenge.md` in this folder (commit 3a7a52a, 2026-12-15T22:37:43Z, sha256 2b39598a7761eab3ca55ae61d5bd7e30198508253a0361f6d13d04263b530d5c). That file is unchanged.
- Scored: 2026-12-18 (UTC)

## What happened

- **A challenge was filed.** ECR and The Left each objected to the joint INTA-ITRE-IMCO decision to open negotiations ([Agence Europe 14004/5, 15 Dec 2026](https://agenceurope.eu/en/bulletin/article/14004/5/european-parliament-plenary-may-have-to-confirm-negotiating-mandate-on-industrial-accelerator-act); [Table.Briefings, 16 Dec 2026](https://table.media/en/europe/news/iaa-mandate-goes-to-a-vote-in-plenary); [Kiprinform, 17 Dec 2026](https://www.kiprinform.com/en/news/european-parliament-backs-mandate-on-industrial-accelerator-act-318-meps-in-favour-185-against/)).
- **Plenary confirmed the mandate 318 to 185, with 20 abstentions**, on Thursday 17 December 2026 ([Agence Europe 14006/3, 17 Dec 2026](https://agenceurope.eu/en/bulletin/article/14006/3/industrial-accelerator-act-european-parliament-confirms-mandate-approved-by-parliamentary-committees)). Kiprinform gives the same tally but dates the vote Tuesday 15 December, which conflicts with the objection deadline; the Agence Europe date is used.
- Not yet checked against the official EP minutes or roll call. The HowTheyVote export (latest vote 26 Nov 2026) does not yet include the December session.

## Scores

| # | Call | Forecast | Outcome | Brier | Log loss |
|---|---|---|---|---|---|
| 1 | Plenary challenge filed | 40% | Yes | 0.360 | 0.916 |
| 2 | Lead objector | ECR 55%, PfE 30%, ESN/cross-group 15% | ECR and The Left | 0.203 (ECR only) | 0.598 (ECR only) |
| 3 | If voted, mandate confirmed | 93% | Yes | 0.005 | 0.073 |
| 4 | Tally (80% intervals) | For 410 (370-450), Against 220 (180-260), Abstain 30 (10-60) | 318 / 185 / 20 | For: **miss** by 92, outside interval. Against and Abstain: inside | |
| 5 | Mandate stands by end of session | 97% | Yes | 0.001 | 0.031 |

Mean over the binary calls 1, 3 and 5: **Brier 0.122, log loss 0.340.** A 50% coin flip scores 0.250 and 0.693.

Against baselines:
- Call 1: a 50% guess beats it (0.250 vs 0.360). The call was wrong-sided.
- Call 3: the measured base rate (16 of 16 challenged mandates confirmed this term; Laplace 17/18 = 94.4%) scores Brier 0.003 and log loss 0.057, slightly better than the 93% call. Shading below the base rate cost a little.
- Call 2: The Left was given no explicit weight, although the forecast's own evidence showed the left forced three of the 16 earlier challenges.
- Call 4: turnout was 523 votes cast, below every one of the 16 base-rate votes (575-664). The forecast did not model low end-of-session turnout, so the For count was far too high. The margin call (For well ahead) was right.

## Process errors, disclosed

1. **Information available but not used.** Agence Europe bulletin 14004/5, dated 15 Dec 2026, already reported that ECR and The Left were mounting challenges. Its title appeared in a search made before the forecast was written, but the article was not opened. With it, call 1 would have been near-certain. The 40% therefore reflects an incomplete search, not genuine uncertainty.
2. **Wrong deadline.** The forecast gave the objection deadline as 16 Dec (from Agence Europe 14003/12). Agence Europe 14004/5 gives midnight Tuesday 15 Dec. The forecast was committed at 22:37 UTC (23:37 Brussels time), about 23 minutes before that deadline. It still predates the vote, but not the filing of the objections.
3. **This call does not count as a clean ex-ante forecast for call 1.** Calls 3 to 5 (plenary outcome and tally) predate the vote and stand as forward calls.

## Lessons for the engine

- Before writing a call, open every dated news item about the event, not just titles.
- Model end-of-session turnout from day-of-week and session timing, not from the base-rate range.
- Use the measured base rate for confirmation unless there is a specific, sourced reason to shade it.
