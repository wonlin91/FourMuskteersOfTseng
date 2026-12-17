# Follow-up with a person who experienced the problem

## Why this follow-up

The outside-review comparison ([../outside-review/](../outside-review/)) delivered the review request to
the right reviewer in both conditions, so it could not test the problem ChangeSignal targets: a change that
never reaches the affected owner. This follow-up asks a person who had that problem to describe it and to
react to a real ChangeSignal card.

## Participant

| Code | Who | Role in their own incident |
|---|---|---|
| P3 | Member of a 3-person research-pipeline team from our early interviews | Author: changed shared pre-processing and candidate ordering without telling the downstream owner |

P3 is outside Group 10 and agreed in writing that their replies may be used in the course report and
published in this repository. Public records use the code P3 only; they contain no name or account.

## Method

- **Format:** asynchronous text interview over a messaging app, 17 December 2026, run by a team member.
  The session was not observed, so we cannot tell how P3 read the card.
- **Part 1 (before):** P3 described their own incident in their own words: what changed, how it was found,
  and how long it took.
- **Part 2 (after):** P3 viewed a screenshot of a real ChangeSignal card, [card-pr10.png](card-pr10.png),
  from the public demo [PR #10](https://github.com/LiLOUIS0803/changesignal-demo/pull/10), and then answered
  questions 3–5. The card names the affected `scoring` module and `pipeline/scoring.py:18`, explains the
  risk, and shows that the owner was requested automatically. A Codex bot review further down that page
  states the bug directly; it was cropped out of the screenshot.
- **Card scenario:** the card comes from an image pipeline, which matches P3's incident closely.

## Results

| | P3 |
|---|---|
| **Before** (own incident) | Changed shared pre-processing, checked only their own lines and pushed. A teammate's score array no longer matched the candidate order. No error was raised; the problem was found only after visualising the results, and took almost a day to trace. Similar problems happened often during integration. |
| **After: Q3** (what the card shows) | Said the card would let them see on the PR page which downstream module and person a pre-processing or ordering change may affect, instead of guessing from memory. Did not name the specific module shown on the card. |
| **After: Q4** (earlier detection) | Judged that the incident would probably have been found earlier, because the card lists the modules that may be affected and they could check them before the whole pipeline ran, especially for changes that raise no error. This is P3's own judgement. |
| **After: Q5** (concerns) | Nothing unhelpful overall; described it as a simple tool that does help. Frequent PRs could make the notifications noisy. |

Full replies: [P3-responses.md](P3-responses.md).

## What this supports and what it does not

- **Supports:** a person outside the team describes the problem from the author's side: they did not know
  who their change would affect, and the resulting silent breakage cost almost a day. After viewing a real
  card, they judged that the incident would probably have been found earlier.
- **Does not support:** a measured reduction in incidents or time. The "after" answers are P3's judgement
  of a past incident, not an observed outcome.
- **Limitations:** one participant, self-reported, text interview without observation, no baseline task.
  P3 had the problem, so they may be more positive than a typical user.
