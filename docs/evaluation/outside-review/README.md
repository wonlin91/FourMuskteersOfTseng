# Outside review: with and without a rule-based impact card

This folder holds the method and coded results of the outside-review comparison cited in the
CP3 report (Evaluation section, page 5).

- [results.md](results.md): decisions and reasons, English and Traditional Chinese
- [results.csv](results.csv): the same data in machine-readable form



## Question

When a teammate changes code that another member's module depends on, does a rule-based
ChangeSignal impact card help the module owner notice the downstream risk before approving?

## Participants

Two reviewers from outside Group 10, coded **S1** and **S2**. Neither reviewer is a team member.


## Tasks

Each round used one change to an image pipeline that selects an object by similarity score. Each
change contained a deliberate error that let the existing tests pass while the pipeline could select
the wrong object.

| Round | Change under review | Deliberate error (as identified by the reviewers) |
|---|---|---|
| 1 | Cropping of candidate boxes | Crops ignored the box origin, so boxes of the same size could read the same pixels |
| 2 | Rescaling of candidate boxes before scoring | Candidates were rescaled but the query was not, so scores were compared on different scales |

## Design

Both reviewers reviewed the **same change** in each round. Round 2 used a **different change** and
**swapped the conditions**, so each reviewer saw one change with the card and one without.

| Round | S1 | S2 |
|---|---|---|
| 1 | Plain PR (no card) | Rule-based card |
| 2 | Rule-based card | Plain PR (no card) |

**Plain PR:** the reviewer saw the GitHub pull request (description and diff) only.

**Rule-based card:** the reviewer also saw a ChangeSignal impact card listing the affected modules,
their owners and possible downstream callers. The study repositories did not run GitHub Actions. For
each card round, the host read the verified GitHub PR and produced the card with the fixed
ChangeSignal runner and **no model key**, so the card contained rule-based output only and no AI
summary.

## Procedure

1. The reviewer received a review request on a live GitHub PR.
2. The reviewer decided whether to approve or request changes, and explained why. Reviewers could
   open the code and related files as they normally would.
3. Agents relayed the materials to the reviewer and, where the reviewer explicitly authorised it,
   submitted the reviewer's decision as a formal GitHub review. Agents did not make or change any
   decision.
4. After all responses were collected, the results were organised by each reviewer's final decision
   and stated reason.

## Outcome measure

A **catch** is a decision to request changes together with a reason that identifies the downstream
risk. The reviewer's decision is counted separately from whether it was submitted to GitHub.


## Results

All four decisions requested changes: two with the rule-based card and two without it. Three
decisions were submitted as formal GitHub reviews. The fourth (round 2, S2) was confirmed privately
after its PR closed and was not submitted to GitHub. One reviewer with the card (round 1, S2)
reported using the card to locate a downstream caller.

| Condition | Decisions | Catches |
|---|---|---|
| Rule-based card | 2 | 2 |
| Plain PR | 2 | 2 |

See [results.md](results.md) for each decision and its reason.

## Interpretation and limitations

Reviewers identified the downstream risk in **both conditions**. This comparison **cannot establish
that the card improves detection**:

- **Ceiling:** every decision caught the error, so the catch measure could not show a difference
  between conditions.
- **Sample size:** two reviewers, four decisions.
- **Different tasks:** the two rounds used different changes, so conditions are not compared on the
  same task within a reviewer.
- **Unequal access:** in round 2, S1 (card condition) received HTTP 403 when opening related files
  and could not verify the scoring formula.
- **Agent relay:** agents passed materials between the host and the reviewers, which differs from
  receiving a review request directly in GitHub.
- **Scope:** only the rule-based card was compared. The AI summary, automated reviewer invitations
  and merge blocking were not part of this comparison.

## How participants are identified

Public records use codes (S1, S2) only. They contain no names, GitHub accounts, or links to the
study PRs and reviews, so a code cannot be matched to a person from this folder. The study PRs
themselves are in public repositories, so this record does not claim full anonymity.

