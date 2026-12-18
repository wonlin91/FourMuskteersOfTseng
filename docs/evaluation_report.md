# ChangeSignal — Evaluation Report (CP2, updated for CP3)

2026-11-29, updated 2026-12-17 · Group 10 · Lead: 李秉倫; metrics tool: 楊子枋 (`evals/session_metrics.py`, issue #14)

This report distinguishes internal checks, reviews by people outside the team and task-based user tests. The evidence register identifies the source and limits of each entry.

## 1. What we set out to show (CP1)

**Success definition (CP1 §4):** when one member changes code in another member's module, the owner reviews and accepts or rejects the change before it is merged, instead of discovering it at integration, and fewer cross-module bugs reach `main`.

**CP1 method:** structured observation and a 5-minute interview with pairs from outside the team. Each pair does a baseline task (plain PRs and LINE) and a ChangeSignal task, in counterbalanced order, with one seeded silent break per task. **CP1 minimum:** at least 6 pairs (12 people outside the team).

**How the sessions were run**
- E2 was a peer review by another group. The findings informed the design decisions in §3.1.
- E4 was an internal role-play. The team used it to rehearse the tasks.

The [protocol](user-testing/session2-protocol.md) is a plan for a facilitated exercise. The register below distinguishes work performed by the team from group review and from a formal user test.

## 2. Evidence

| # | What | Who | Date | Counted as user test? | Source |
|---|---|---|---|---|---|
| E1 | Internal workflow demonstration | Project team | 2026-11-23 | No (team members who knew the seeded break) | See the technical walkthrough under E1. |
| E2 | Week 12 cross-team review | Group 21 (4 people outside the team) | 2026-11-23/24 | **Yes, Session 1** (self-run by the reviewers, not observed by us) | [Group review and design decisions, §3.1](design_rationale.md#e2-group-review) |
| E3 | Prompt test suite, 13 cases, live model | yixiang0706, FatFang | 2026-11-24 | No (automated) | `evals/results/20261124-*.md`; PR #26 |
| E4 | Internal controlled trial: reason vs. empty description | team role-play, one account | 2026-11-29 | No | [Internal technical rehearsal](user-testing/internal-20261129-roleplay.md) |
| E5 | Merge-day fresh clone of `main` | run by Claude Code for 李秉倫 | 2026-11-29 | No | `docs/merge_day.md` |
| E6 | Outside review: card vs. plain PR, 2 reviewers × 2 rounds | S1, S2 (outside the team) | 2026-12 (CP3) | **Yes** (comparison, not observed) | [outside-review/](evaluation/outside-review/README.md) |
| E7 | Follow-up interview with a person who had the problem, before/after viewing a real card | Tester (outside the team) | 2026-12-17 | **Yes** (text interview, not observed) | [interview-followup/](evaluation/interview-followup/README.md) |

### E1 — Internal workflow demonstration
- The team used an example change to compare the automated explanation with the code, the workflow result and the owner decision.
- **Card:** listed `scoring` and named `zip(boxes, scores)` at `pipeline/scoring.py:18`. It also warned that `max()` raises `ValueError` when every box is filtered out.
- The change author and the owner review the request separately. Check the owner decision against the current revision.

### E2 — Session 1: Group 21's cross-team review
Group 21 ran our `main` at `6e2c1a0` on their own machines, following Track A.

The row labels below match [the design rationale, §3.1](design_rationale.md#e2-group-review). Entries 1–3 link issues to changes. A4 records a test result separately.

**What they did:**
- Simulated a change to a file owned by another member.
- Checked that `owner-ack` went `pending` → `success` after the owner approved, and back to `pending` after a new commit.
- Ran case 12 without an API key.
- Read PR #26 and the demonstration pull request.
- 199 tests passed for them.

**Findings, and what we changed:**

| Design entry and finding | Severity they gave | Our change |
|---|---|---|
| 1 · README omits `changesignal-review.yml`, so an owner's approval would not recompute `owner-ack` | blocks the main task (when installed in another repository) | Issue #28 → PR #34: step-by-step setup with both workflows, the `LLM_API_KEY` environment, and an acceptance check |
| 2 · Without the AI, an unrelated description (case 12, a lunch notice) was shown as "reason given" | will confuse users or reviewers | Issue #29 → PR #32: shown as unverified ("please check that it explains this change"), with a regression test |
| 3 · Green status said "No other member's module is affected" while a caller's owner had been asked | will confuse users or reviewers | Issue #30 → PR #33: the status names the owners who were asked |
| A4 · PR #26 reported test results but left "I read every line" and "tests pass" unticked | — | Guideline R1 (PR #31) |

**Strength they named:** the card's "what could go wrong, where in the code, what to check" let an owner verify the AI's claim with their own input.

**Limits:**
- We did not observe the session.
- There was no seeded-break owner task and no interview, so this session gives no data on owner awareness or time.

### E3 — Prompt test suite
Model `claude-opus-5-5`, rule-based checks (DECISIONS.md "Prompt test cases and how they are checked").

| Run | Prompt commit | Result |
|---|---|---|
| 2026-11-24 02:09 | `37b80a7` | 12/12 |
| 2026-11-24 02:14 (case 13 added) | `37b80a7` | 12/13: case 13 (two risks in one module) failed |
| 2026-11-24 02:16 (prompt fixed in PR #26) | `33c3653` | 13/13 |

This is the required fail → fix → rerun cycle. It is one run per prompt version, so it is not a reliability rate.

**Final version (CP3):** neither `changesignal/prompts/` nor `changesignal/card/ai_draft.py` (model `claude-opus-5-5`) has changed since `33c3653`, so the 13/13 run is the result for the prompt and model on the final version. Later card changes (#52, #57) only affect how the reply is rendered and are covered by the unit tests in CI.

### E4 — Internal controlled trial (2026-11-29)
**Setup:**
- Team members compared two example changes and checked the bot response to each description.
- A team member prepared the example changes. Review the bot response against the diff, then inspect the approval state separately.
- The rehearsal treated the owner decision separately from the bot response.

**What the trial showed:**
- **Reason check.** Compare the explanation with the change and identify the line that supports it.
- **Risk warning:** both cards warned that crops could be paired with the wrong boxes.
- **Downstream code missing:** neither card named `scoring.py`. The author account owns `scoring`, and ChangeSignal leaves the author's own modules off the card, so this comes from the role setup. In E1 the author did not own `scoring`, and the card named it.
- **Seeded break reproduced:** run locally, the change selected `book` instead of `cup`, and the 3 existing tests still passed.
- A successful workflow does not establish that the repository enforces owner approval.

### E5 — Merge day
- Fresh clone of `main` at `24d22e4`, following only README "Develop": 213 tests passed (Python 3.14.4).
- `main`'s ruleset requires 1 approval and the `changesignal/owner-ack` status.
- Details: `docs/merge_day.md`.

### E6 — Outside review (CP3)
- Two reviewers outside the team each reviewed the seeded break twice, once with the rule-based card and once as a plain PR, in counterbalanced order.
- **Result:** all 4 decisions requested changes (card 2/2, plain PR 2/2). The seeded break was found in both conditions, so this comparison **cannot establish that the card improves detection** (ceiling effect).
- In both conditions the review request already reached the right reviewer, so the comparison did not test the problem ChangeSignal targets: a change that never reaches the affected owner.
- Details: [results](evaluation/outside-review/results.md).

### E7 — Follow-up with a person who had the problem (CP3)
- **Before:** Tester changed shared pre-processing without telling the downstream owner. No error was raised; the mismatch was found only after visualising results and took almost a day to trace.
- **After viewing a real card:** Tester judged that the incident would probably have been found earlier, because the card lists the modules that may be affected. This is Tester's own judgement, not a measured outcome. Concern: frequent PRs could make notifications noisy.
- **Limits:** one participant, self-reported, not observed, no baseline task.
- Details: [README](evaluation/interview-followup/README.md).

## 3. Metrics against CP1 thresholds

| Metric (CP1) | Threshold (CP1) | Evidence | Status |
|---|---|---|---|
| Owner awareness before merge | Owners review ≥ 90% of cross-module changes before merge | E1: 1/1, but the owner was a team member who knew the break. E6: the request reached the right reviewer in both conditions, so the card made no difference here | Not shown |
| Escaped breaks | Seeded break caught before merge in ≥ 5 of 6 pairs, clearly more than baseline | E6: caught in 4/4 decisions, 2/2 with the card and 2/2 without. Tests stayed green in E1 and E4, so tests alone would not catch it. | Met with the card, but no difference from baseline (2 reviewers, not 6 pairs) |
| Time to diagnose | Minutes from failing integration to finding the change | E7: Tester reports almost a day without the tool (self-report, one incident). Not measured with the tool | Not measured |
| Card quality | ≥ 70% of cards rated 4–5; < 1 in 5 cards lists a wrong module | E3 covers fixed prompt cases. E4 rehearses the review steps. These checks do not measure whether a new user can identify and fix a risk. | Not tested with users |
| Author wrote a reason | (CP1 interview metric) | E4: the card told the two cases apart (reason / no reason). E2 showed that, without the AI, unrelated text passed as a reason; fixed in #32. | Internal only |

## 4. What we have not tested yet

- **Independent task testing.** E2 was a peer review. E4 was an internal role-play. Neither establishes how a new user would complete the task independently.
- **The baseline condition:** E6 compared card vs. plain PR, but both conditions reached ceiling. No comparison with LINE.
- **Card ratings and interview metrics** (willingness to adopt, perceived overhead).
- **More than one scenario:** only the `crop_regions` image-pipeline case; no front-end or API case like interviewee A's.
- **Use over time:** multiple owners, many PRs over time (noise, fatigue), and an owner who replies the next day.
- **Installation by a team that is not ours:** Group 21 ran our repo locally. Nobody outside the team has followed the new README into their own repository yet.
- **Cost per card:** not measured. The full prompt suite costs about US$1–2 per run (README).

## 5. Threats to validity

- **Internal checks are not user tests.** In E1 and E4 the participants designed the seeded break.
- **Session 1 was self-run by the reviewers.** We did not observe it, and its goal was a review, not the CP1 task.
- **One run per condition.** LLM output varies between runs; a correct card is not a quality rate.
- **Role setup affects the card.** In E4 the author owned `scoring`, so the card left it off; E1 and E4 are not directly comparable.
- **Task scope.** The role-play exercised a prepared example. It cannot establish performance with a new task.
- **We built and judge the tool.** We wrote the tool, the scenario and the checks. Mitigations:
  - the CP1 thresholds were fixed in advance;
  - the prompt suite uses fixed rule checks rather than an LLM judge;
  - The workflow metrics utility defines the measurement fields. It cannot establish how long a person spent reviewing code.
- **Sample:** CP1 interviewees, Group 21 and planned participants are all graduate students.
- **Versions:**
  - E2 is the group review. The table in §2 identifies the corresponding design entries.
  - `main` is now at `24d22e4`.

## 6. Status at CP3

- E6 and E7 were added for CP3 (see §2). Neither shows a measured improvement; E7 is one person's judgement.
- [ ] Decide whether the card should mention the author's own downstream code (E4).
- [ ] Measure tokens and cost per card from the API usage fields.
- [ ] Re-check open PRs when `modules.yml` changes on `main` (deferred in "Third Codex review of PR #4 (blockers only)").

**If we continued:** use a task where the plain PR does *not* reach the affected owner, and measure whether the owner is asked before merge and how long diagnosis takes, so the comparison avoids the ceiling seen in E6.
