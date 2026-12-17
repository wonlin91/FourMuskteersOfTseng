# Follow-up with people who experienced the problem



## Why this follow-up

The outside-review comparison (`docs/evaluation/outside-review/`) delivered the review request to the right
reviewer in both conditions, so it could not test the problem ChangeSignal targets: a change that never
reaches the affected owner. This follow-up asks people who had that problem to describe it and to react to a
real ChangeSignal card.

## Participants

| Code | Who | Role in their own incident | Relation to earlier records |
|---|---|---|---|
| P3 | Member of a 3-person research pipeline | Author: changed candidate ordering and shared pre-processing without telling the downstream owner | **New participant.** Not CP1 interviewee B, who owned scoring and was the affected owner |

Both participants are outside Group 10. Both agreed in writing that their anonymised replies may be used
in the course report and published in this public repository.

## Method

- **Format:** asynchronous text interview over a messaging app, 17 December 2026. The interviewer was
  wonlin91. No session was observed, so we cannot tell how participants read the card.
- **Part 1 (before):** participants described their own incident in their own words: what changed, how it
  was found, how long it took to find and to fix.
- **Part 2 (after):** participants view a screenshot of a real ChangeSignal card,
  [card-pr10.png](card-pr10.png), from the public demo
  [PR #10](https://github.com/LiLOUIS0803/changesignal-demo/pull/10). The card names the affected `scoring`
  module and `pipeline/scoring.py:18`, explains the risk, and shows that the owner was requested
  automatically. A Codex bot review further down that page states the bug directly; it was cropped out of the
  screenshot. Participants then answered: which module and person the change affects and where they saw
  it (Q3); whether their past incident would have been found earlier (Q4); what did not help or was unclear
  (Q5).
- **Card scenario:** the card comes from an image pipeline. It matches P3's incident closely. A's incident was
  a front-end and API change; ChangeSignal's caller analysis covers Python only, so for A the card shows the
  kind of information the tool gives, not their own case.

## Results

| Code | Before (own incident, Part 1) | After (Q3–Q4) | Concerns (Q5) | Status |
|---|---|---|---|---|
| P3 | Changed ordering and pre-processing, checked only their own lines and pushed. The downstream score array no longer matched the box order. No error was raised; about 1 day to trace, 1–2 times a week during integration. | Expects the PR page to show which downstream module and person are affected, so the downstream owner would ask before merge. | The summary may miss implicit contracts such as "boxes and scores share the same order"; frequent changes during integration could cause notification fatigue. | **Q3–Q5 answered before seeing the tool; own experience not yet confirmed** |

Full replies: [A-responses.md](A-responses.md), [P3-responses.md](P3-responses.md).

## What this supports and what it does not

- **Supports:** people outside the team describe the problem from both sides, the author who did not know who was affected (P3). Both describe silent breakage found late, with hours to
  a day of rework.
- **Does not yet support:** that ChangeSignal reduced the problem. Until questions 3–5 are re-answered after
  viewing the card, the "after" column records what participants expect, based on our description.
- **Limitations:** one participants, self-reported, no observation, no baseline task. Participant is
  person who had the problem, so they may be more positive than a typical user.
