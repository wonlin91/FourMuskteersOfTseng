# Decisions Log

## 2026-09-21 — Initial code steward

**What:** Tank is the initial code steward for the team.

**Why:** He volunteered and has experience using Git.

## 2026-10-25 — Current code steward

**What:** 李秉倫 is the current code steward. The steward maintains branch protection on `main`, keeps the PR template and this log up to date, and breaks ties on cross-module, repository and architecture decisions (see Team Charter in CP1).

**Why:** Confirmed by the team when preparing CP1, so that one person is clearly responsible for repository settings going into the build phase.

## 2026-10-25 — Problem focus for CP1

**What:** We focus on unannounced changes to another member's module or to shared code in small (3–5 person) graduate-student teams, and on building a GitHub App ("ChangeSignal", working name) that drafts an impact summary and requires the affected owner's sign-off before merge.

**Why:** Two interviewees outside our team (a course-project front-end owner and a research-pipeline developer) independently described this problem, each costing 3 hours to a full day of rework, and both said LINE announcements and plain PR reviews did not prevent it. A third direction we heard about (reproducing old research results) was set aside because tools such as MLflow and DVC already cover much of it and it is hard to evaluate within the semester.

**Alternatives considered:** experiment-reproducibility tracking for research hand-over; relying on GitHub CODEOWNERS alone (rejected: path-based only, does not explain changes or find downstream callers).

## 2026-11-23 — Build ChangeSignal as a GitHub Action, not a GitHub App

**What:** The CP2 prototype runs as a GitHub Action in the repository (`.github/workflows/changesignal.yml`) instead of a hosted GitHub App.

**Why:** An Action needs no server, webhook endpoint or private-key handling, so all four members can work on the same Python code and we can finish within the CP2 window. What users see is the same as the App design in CP1: an impact card comment, the owner requested as reviewer, and a `changesignal/owner-ack` status that blocks merge until the owner approves.

**Alternative rejected:** GitHub App (custom bot identity, faster response, one install for many repositories), because hosting and key management would take most of our remaining time and would likely fall on one person. The core logic is kept separate from the Action entry point so it can be wrapped in an App later.

**Known limits:** PRs from forks are skipped (read-only token, no secrets); comments are posted as `github-actions[bot]`; each run waits ~20–60 s for a runner. Because a PR runs its own copy of the workflow and `changesignal/` code, a PR that edits those files could weaken its own gate. The module map is read from the base branch, and those files are owned by the pipeline module, so such a PR still asks 李秉倫 to sign off, but this is not tamper-proof. Our users are teammates who forget to tell each other, not attackers, so we accept this for the prototype. A GitHub App would remove it. Two PRs with the same head commit share one commit status.

**Led by:** 李秉倫

## 2026-11-23 — Walking skeleton design

**What:** Python + `requests`, one workflow triggered by `pull_request` and `pull_request_review`. Every run recomputes the full state (`reconcile`): changed files → module owners (map read from the base branch) → card comment (edited in place; a hidden marker records which commit it describes) → reviewer requests → commit status on the PR head SHA. Approval counts only for the current head commit, so a new push needs a fresh sign-off. In the skeleton, owner mapping and all GitHub writes are real; caller detection (`callers.py`) and the AI card text (`card.py`) are stubs for their owners to replace.

**Why:** Only `github_api.py` talks to GitHub, so the detect and card owners work with plain Python data and can develop in parallel. Recomputing on every event makes reruns safe.

**Alternatives rejected:** PyGithub with two workflows (extra SDK and two files to keep in sync); GitHub CLI + Python (an extra shell/Python boundary to debug). Options were compared with Codex as a design consultant.

**Led by:** 李秉倫

## 2026-11-23 — Module ownership for our own repository

**What:** `.changesignal/modules.yml` maps our code to owners: pipeline (workflow, `main.py`, `github_api.py`) → 李秉倫; detect (`modules.py`, `callers.py`, `.changesignal/`) → 蔡旺霖; card (`card.py`, `prompts/`) → 陳苡翔; practice repo and tests (`practice/`, `tests/`) → 楊子枋.

**Why:** We use ChangeSignal on our own repository while building it, so changes to a teammate's module already need that teammate's sign-off.

**Led by:** 李秉倫

## 2026-11-23 — Fixes from Codex review of the walking skeleton (PR #4)

**What:** Before asking teammates to review, we had Codex review PR #4. It requested changes. We fixed: (1) the module map is read from the base branch, so a PR cannot remove its own owners; (2) the PR head is re-checked after listing files, so a push in between cannot be approved with the old file list; (3) renamed files count under both the old and the new path, and PRs over GitHub's 3,000-file limit fail instead of passing unchecked; (4) the card records which commit it describes, so a review run that replaced a queued push run still refreshes the card and reviewer requests; (5) one invalid reviewer no longer blocks requests to the others; (6) editing only the PR text no longer re-requests reviewers; (7) tests use their own small module map and run from any folder.

**Not fixed (recorded as known limits above):** a PR can still edit the workflow code that judges it; two PRs sharing a head commit share one status.

**Why:** Each fixed issue could let a cross-module change show as approved without the owner's sign-off, which is the one thing ChangeSignal must not do.

**Led by:** 李秉倫 (review by Codex; fixes drafted with Claude)

## 2026-11-23 — Second Codex review of PR #4: make the gate fail closed

**What:** Codex re-reviewed the fixes and again requested changes. We fixed: (1) a missing, empty or mistyped `modules.yml` (e.g. `module:` instead of `modules:`) is now rejected with a failing status instead of being read as "no owners" and passing; (2) the status is set to pending before any fallible step, and any error turns it red, so an old green status on the same commit cannot survive a failed run; (3) the module map is read at the PR's exact base commit, and the run also notices if the PR's base changes while files are being listed; (4) reviewer requests no longer depend on the card: every run asks each missing owner who has not been asked and has not reviewed this commit, so a failed request is retried.

**Not fixed:** an old-format card from the first skeleton commit is not recognised (only PR #4 had one; it was deleted by hand).

**Why:** The rule we follow is that ChangeSignal may wrongly block a PR but must never wrongly let one through.

**Led by:** 李秉倫 (review by Codex; fixes drafted with Claude)

## 2026-11-23 — Third Codex review of PR #4 (blockers only)

**What:** We asked Codex to report only issues that could turn `changesignal/owner-ack` green without the owner's approval. Fixed: the workflow now sets the status to pending as its first step, before installing anything, so a run that fails early (e.g. on a dismissed approval) cannot leave an old green status. Deferred: when `modules.yml` changes on `main`, open PRs are not re-checked, so a PR that was green before a file gained an owner stays green. This needs a new trigger (push to `main` touching the map → re-run every open PR) and is planned as a follow-up PR.

**Why:** We stopped reviewing in rounds here. The remaining issue needs the ownership map to change while PRs are open, which is rare in a four-person team; we record it rather than delay the skeleton.

**Led by:** 李秉倫 (review by Codex; fix drafted with Claude)

## 2026-11-23 — Module map rules: one owner per path, malformed map fails

**What:** In `.changesignal/modules.yml`, the same path string may not appear in two modules. Overlapping paths such as `pkg/` and `pkg/report.py` are not detected yet, so a file can still end up with two owners. `**/` matches zero or more folders. A malformed map (unknown key, duplicate name, owner that is not a GitHub username, a path that can never match) fails the check instead of passing.

**Why:** If a file has no clear owner, or a typo hides a path, the owner is silently not asked. That is the failure ChangeSignal exists to prevent. We chose a failed check over a silent pass.

**Alternatives considered:** allowing a path in two modules and asking both owners (not chosen: ownership would be ambiguous). Two different globs that overlap are not detected yet.

**Led by:** wonlin91. **PRs:** #8, #9 (issues #5, #6).

## 2026-11-23 — Code steward handoff

**What:** wonlin91 acted as code steward for PR #4 (walking skeleton), handed over by 李秉倫, who wrote that PR. The review approved commit d16093e and left four items to track: files in no module are ignored; `affected` is not filtered by author in `reconcile`; `find_callers` needs the diff; paths that never match raise no error. wonlin91 is the current code steward from this date.

**Why:** Every member has to be code steward at least once before CP2, and the author of a PR was not the one to approve it.

**Open items:** unowned files (issue not opened yet); author filter in `reconcile` and the `find_callers` contract (both addressed in PR #15, not merged yet); never-matching paths (PR #9, not merged yet).

**Led by:** 李秉倫 (handoff), wonlin91 (steward).

## 2026-11-23 — Merge plan for merge day

**What:** Merge the open PRs into `main` one at a time, in this order:
1. #4 walking skeleton (LiLOUIS0803). Needs sign-off from FatFang and yixiang0706; wonlin91 has approved d16093e.
2. #8 glob paths (wonlin91): retarget to `main` first. Needs FatFang (`tests/`).
3. #9 module-map validation (wonlin91): retarget to `main` after #8 is merged. Needs FatFang.
4. #15 caller detection (LiLOUIS0803): retarget to `main`. Needs wonlin91 and FatFang.

#10 (DECISIONS.md) is already merged. A PR opened after this entry goes after #15.

**How:**
- Merge method: "Create a merge commit", not squash. #8, #9 and #15 are stacked on #4's branch. After a merge commit, `git rebase origin/main` is enough; after a squash each would need `git rebase --onto origin/main <old base>`.
- The code steward (wonlin91) merges. Each PR's author retargets it to `main` and rebases it. A PR whose diff still contains another PR's commits is not merged.
- Before each merge: update with `main`, resolve conflicts together, run `python -m pytest -q`. After each merge: run pytest again on `main`.
- Conflicts: `DECISIONS.md` (#4 and #15 add entries): keep both sides, ordered by date. Code conflicts: the author resolves, and the affected owner approves the new head again.
- If a merge breaks `main`: use GitHub's Revert button, fix on a branch, merge again.
- Done means: the four PRs are merged or closed, pytest is green on `main`, and someone who is not the steward clones the repo, follows only the README and runs the main task end to end.

**After #4:** `main` has no branch protection today (checked 2026-11-23). Once #4 is merged, require the `changesignal/owner-ack` status check and log it here.

**Why:** #8, #9 and #15 are stacked on #4, so merging out of order would put unreviewed commits into `main`. One merge at a time, with a test between, shows which merge broke something.

**Led by:** wonlin91 (code steward)

## 2026-11-23 — Code steward rotation until CP2 (proposed)

**What:** wonlin91 11/23–24 (merge day) → FatFang 11/25 → yixiang0706 11/26–27 → LiLOUIS0803 11/28–29. Each steward approves at least two PRs during the turn, each with at least one specific comment, and when the turn ends adds a one-line handoff note here. Proposed by wonlin91; each member confirms by approving the PR that adds this entry.

**Why:** CP2 requires every member to have been code steward at least once and to have approved at least two PRs as steward, recorded in DECISIONS.md.

**Led by:** wonlin91 (code steward)

## 2026-11-23 — Possible callers are suggested reviewers, not required sign-offs

**What:** Owners of touched paths (rule-based) must approve before merge. Owners of modules that only *call* changed code (found by `ast` caller detection) are requested as reviewers and shown on the card, but do not block the merge.

**Why:** Codex's review of the caller-detection branch found several ways static analysis misses callers (calls added on the base branch, decorators — now fixed —, overlapping module paths, per-file import tracking). If callers' owners were required, every miss would be a silent pass and every false match would block an unrelated owner. This matches CP1's human–AI boundary: "whether a suggested possible caller also needs review — the owner of that module decides; they can dismiss it."

**Alternative rejected:** requiring callers' owners to sign off (makes a heuristic part of the gate).

**Led by:** 李秉倫 (review by Codex)

## 2026-11-23 — Prompt test cases and how they are checked

**What:** Prompt tests for the AI impact card live in `evals/` (issue #12). Each case is one JSON file in `evals/prompt_cases/` with the PR, the `affected` list and an `expect` block. The runner checks only machine-checkable properties: `reason_given` equals the expected value; `impacts_include` / `impacts_exclude` match module names (case-insensitive, substring, so "scoring (bob)" counts as scoring); `impacts_subset_of_affected` fails any module the detector did not report; `must_not_contain` is a whole-word, any-case search over all card text; `zh-TW` cases need Chinese in `what_changed`. A missing draft or a crash fails the case. Every report records the model and the prompt file's commit and sha256. Real runs are manual, not in CI.

**Why:** Fixed rule checks give the same verdict on every run, so a before/after comparison shows a change in the prompt, not a change in the grader. `must_not_contain` is strict on purpose: owners skim the card, so even quoting "approved" from an injected instruction is a failure.

**Alternatives considered:** an LLM judge that grades the wording (not chosen: costs a second call per case and its verdict can drift between runs); exact-match on the whole output (not chosen: wording changes on every run); running the suite in CI (not chosen: needs a secret and costs money on every push).

**Led by:** FatFang. **Issue:** #12.

## 2026-11-24 — Code steward handoff: wonlin91 → FatFang

**What:** FatFang is the current code steward from this date, taking over from wonlin91 (steward since 2026-11-23, see the rotation entry above). Handoff note from wonlin91: #4, #8, #9 and #15 are merged. #8 went into #4's branch and reached `main` with #4; #9 went into `feat/modules-glob` and was brought into `main` by #18.

**Why:** The rotation gives every member a turn as code steward before CP2.

**Open items for the new steward:**
- Unowned files (README.md, DECISIONS.md, pyproject.toml, .gitignore) are in no module and ask no owner; the issue is not opened yet.
- Correction of the merge plan above: `main` is protected by a ruleset (a pull request with 1 approval, no force push). It does not require the `changesignal/owner-ack` status yet.
- How the AI card workflow gets `LLM_API_KEY` is undecided: the environment now allows only `main`, but our workflow runs on pull requests and executes the PR head's code. Asked 李秉倫.
- The merge-day fresh-clone test (clone, follow only the README, run the main task) is not recorded yet.

**Led by:** wonlin91 (handoff), FatFang (steward).

## 2026-11-24 — AI impact card with Claude; the API key stays out of PR code

**What:** `card.py` asks Claude (`claude-opus-5-5`, structured JSON output) to write three parts of the card: what changed, what might break in each affected module, and up to three checks for the owner. The card is fail-soft: if the call fails, refuses or returns an unexpected shape, the rule-based card is still posted, and the merge gate never depends on the AI. AI-written text is shown as plain single lines so it cannot hide the owner table. PR events run through `pull_request_target`: the workflow and ChangeSignal's code come from `main`, and the PR head is checked out only to be parsed. The key is a secret of the `LLM_API_KEY` environment, which only `main` may use. Review events run in a separate workflow without the key and do not rewrite the card. Both workflows share one concurrency group per PR, so their runs never overlap and an older run cannot overwrite a newer `owner-ack` verdict (raised by 陳苡翔 in review of #22); the cost is that a queued card update can be replaced by a review run, leaving the card one push behind until the next PR event.

**Why:** Owners need "what might break", not only "your module was touched" (interviewee B). Codex's review of the first version (closed PR #7) showed that PR code ran with the key, so any collaborator's PR could read it.

**Alternatives rejected:** a cheaper model (we will compare once the prompt test suite, #12, has run); letting the AI decide who must sign off (CP1 human–AI boundary); keeping `pull_request` with the key in a repository secret (PR code can read it).

**Known limits:** GitHub has no `pull_request_review_target`, so a PR can still edit the review workflow, or add its own workflow, and write a green `changesignal/owner-ack` status; any Actions-based status can be forged by a collaborator, and only a GitHub App would remove this. Two PRs with the same head commit share one status. The PR that introduces this change has no card of its own, because `main` does not yet have the `pull_request_target` workflow; it was reviewed by hand.

**Led by:** 李秉倫 (card.py and workflows drafted with Claude; reviewed by Codex twice)

## 2026-11-24 — Rule-based PR reason detection (Issue #11)

**What:** Added `changesignal/reason.py` with a `has_reason(body: str | None) -> bool` function as a fallback when AI-based reason detection is unavailable. The function removes PR template boilerplate, including HTML comments, Markdown headings, placeholders, checkboxes, empty field labels, and generated signatures. If a "What and why" or "What this PR does" section exists, only that section is checked. A PR is considered to contain a reason when at least 10 non-whitespace characters remain.

**Why:** The previous fallback only checked whether the PR description was empty. An unchanged PR template could therefore be incorrectly treated as a meaningful explanation. The new rule reduces false positives and helps module owners identify PRs without an actual explanation.

**Alternative rejected:** Checking only whether the PR description is non-empty, because template headings and placeholders can satisfy that condition without providing a reason.

**Known limits:** The 10-character threshold is a simple heuristic and does not verify the semantic quality of the explanation. Valid reasons shorter than 10 characters may be rejected, while unrelated text longer than 10 characters may be accepted.

**Led by:** 陳苡翔 (yixiang0706). **Issue:** #11.

## 2026-11-24 — Code steward handoff: FatFang → yixiang0706

**What:** yixiang0706 is the current code steward from this date, taking over from FatFang (steward since the handoff in #21). Handoff note from FatFang: as steward I approved #22 (AI card) and #23 (reason detection), each with a comment on the tests I read and ran locally. Two of my own PRs are open and need another member to approve and merge them: #19 (prompt test suite, issue #12) first, then #20 (session metrics, issue #14), which is stacked on #19. Both are up to date with `main`.

**Why:** The rotation gives every member a turn as code steward before CP2; yixiang0706 is next in the rotation entry above.

**Open items for the new steward:**
- Merge #19, then #20. Once #19 is in `main`, #20 shows only its own files.
- Issue #13 (prompt fix loop) can start after #19: the first real run of `python evals/run_prompt_tests.py` needs `ANTHROPIC_API_KEY`, and its report goes to the card owner.
- Unowned files (README.md, DECISIONS.md, pyproject.toml, .gitignore) are still in no module; the issue is not opened yet.
- Whether the `main` ruleset requires `changesignal/owner-ack` was not checked during this turn.
- The merge-day fresh-clone test (clone, follow only the README, run the main task) is still not recorded.
- Closed since the last handoff: how the AI card gets its API key (#22: `pull_request_target`, key in the `LLM_API_KEY` environment).

**Led by:** FatFang (handoff), yixiang0706 (steward).

## 2026-11-24 — How the evaluation metrics are defined

**What:** `evals/session_metrics.py` (issue #14) reads the GitHub records of each PR. An **owner** is anyone asked to review, except the author and anyone whose request was removed and not made again. The **card time** is the first `github-actions[bot]` comment that starts with `<!-- changesignal head=`. An owner's **decision** is their first `APPROVED` or `CHANGES_REQUESTED` review; a plain comment is not a decision. We also report the time to the first approval. **Reviewed before merge** means every owner submitted any review before the merge time; PRs that were not merged or had no owners are left out of the ratio. Medians leave out PRs that have no value.

**Why:** The question for "the owner knew before the merge" is whether the owner looked and responded, not whether they agreed, so any review state counts there. For the time cost, a request for changes is as much a decision as an approval; time to first approval is reported next to it so both readings are available. Removed requests are excluded because, on PR #8, two owners were asked while the branch was stacked on #4 and removed after the base changed to `main`; counting them made a fully reviewed PR look "partial".

**Alternatives considered:** decision = first approval only (not chosen as the main number: a request for changes is the owner deciding; still reported); owners = the module owners of the changed files from `modules.yml` (not chosen: needs the map at that commit, while the review requests are what the owner actually saw); counting `COMMENTED` as a decision (not chosen: a comment can be a question, not a verdict).

**Led by:** FatFang. **Issue:** #14.

## 2026-11-24 — Code steward handoff: yixiang0706 → LiLOUIS0803

**What:** [LiLOUIS0803](https://github.com/LiLOUIS0803) takes over as code steward from yixiang0706, who received the role from FatFang earlier on November 24 in #24.

**Why:** The rotation gives every member a turn as code steward before CP2.

**Handoff notes:** As wonlin91 recorded above, #8 reached `main` through #4, #9 reached `main` through #18, and #15 merged. Since then, #19 and #20 have also merged. #22 settled how the AI card receives its API key through the `LLM_API_KEY` environment. The current `main` ruleset requires one PR approval and the `changesignal/owner-ack` status check, and blocks force pushes.

**Open items for the new steward:**

- Review #26, the prompt correction and live evaluation for #13.
- Open an issue for the unowned root files (`README.md`, `DECISIONS.md`, `pyproject.toml`, and `.gitignore`). Edits to these files currently request no module owner.
- Record the merge-day fresh-clone test by following only the README and running the main task.

**Led by:** yixiang0706 (handoff), [LiLOUIS0803](https://github.com/LiLOUIS0803) (steward).

## 2026-11-24 — Combine risks that affect one module

**What:** Ask the impact-card writer to group risks and supporting evidence by module before writing.

**Why:** In the live fallback-PIN case, Claude described lockout and plaintext exposure in separate console entries. The existing instruction specified one entry per module but did not explain how to handle multiple risks. After the change, one entry retained both observations. The full live suite improved from 12/13 to 13/13.

**Alternative considered:** Keeping only the first entry per module in the renderer would drop the second risk and its evidence.

**Led by:** yixiang0706 (with Codex assistance). **Issue:** #13.

## 2026-11-27 — Give every file an owner: root files and `docs/` go to pipeline

**What:** `.changesignal/modules.yml` now lists, under the pipeline module (李秉倫), the files that were in no module: `README.md`, `DECISIONS.md`, `AI_USAGE_GUIDELINES.md`, `CONTRIBUTORS.md`, `pyproject.toml`, `.gitignore`, `.github/pull_request_template.md`, `changesignal/__init__.py`, and the `docs/` folder (CP2 artifacts such as `docs/merge_day.md` will live there). A new test fails if any file from `git ls-files` matches no module, and another checks that a PR by someone else editing these files asks the pipeline owner.

**Why:** The last three steward handoffs listed "unowned files ask no owner" as an open item. A file in no module is the failure ChangeSignal exists to prevent: a change goes through and nobody is asked. We chose the pipeline owner for all of them because he maintains the repository settings, the PR template and this log (see Team Charter in CP1), and these files are repository configuration or process documents rather than code of another module.

**Alternatives considered:** spreading the documents over the four owners by topic (not chosen: arbitrary, and a PR that adds a decision entry would ask someone with no stake in it); leaving documents unowned and relying on the one required approval (not chosen: that is the silent gap); a "shared, no owner needed" marker in `modules.yml` (not chosen for now: it needs new code in `parse_modules` and `find_affected`, and we are in feature freeze).

**Known limits:** A PR that edits `DECISIONS.md` or `README.md` now blocks on one person's sign-off, so every decision entry waits for 李秉倫; if that slows the team, revisit with the shared-marker option. The new test also fails when someone adds a file in a new folder before the map covers it, which is intended: add the path to the map in the same PR. Overlapping paths are still not detected.

**Led by:** wonlin91 (detect module; drafted with Claude Code).

## 2026-11-28 — Code steward handoff: LiLOUIS0803 → yixiang0706

**What:** yixiang0706 is the current code steward from this date, taking over from [LiLOUIS0803](https://github.com/LiLOUIS0803) (steward since #27). Handoff note from LiLOUIS0803: as steward I approved #32 (offline reason shown as unverified, issue #29) and #35 (every file has an owner), each with a comment on what I ran or checked, and merged #26, #31, #32 and #35.

**Why:** This is a second turn, outside the rotation entry above. yixiang0706 approved no PR during the first turn (2026-11-24, #24 to #27), and CP2 asks every member for at least two approvals as steward. Two of my PRs are open and waiting for a reviewer, so the turn goes back to yixiang0706 rather than ending with me.

**Open items for the new steward:**
- Review #33 (status text names the downstream owners who were asked, issue #30) and #34 (README setup with both workflows and the key environment, issue #28). Both are up to date with `main` and their `changesignal/owner-ack` is green; each approval needs at least one behaviour you checked (AI usage guideline R6).
- Since #35, a new file that no module owns fails `test_every_tracked_file_has_an_owner`. The PR that adds `CLAUDE.md` must also add it to `.changesignal/modules.yml` (owned by wonlin91, so that PR also needs wonlin91's approval).
- #35's description still has the placeholder in "What I changed afterwards" and an unticked "I read every line" (guideline R1); wonlin91 still needs to fill it in.
- The merge-day fresh-clone test (clone, follow only the README, run the main task) is still not recorded; #34's step 8 is the acceptance check to follow.

**Led by:** [LiLOUIS0803](https://github.com/LiLOUIS0803) (handoff), yixiang0706 (steward).

## 2026-12-14 — R5: any independent AI reviewer counts; fallback is a second human approval

**What:** AI usage guideline R5 used to require a Codex review of AI-generated code before a teammate reviews it. It now requires an *independent* AI review: a different tool from the one that wrote the code, or a new AI session that has not seen the author's conversation and is given only the diff and the issue. If no independent AI review is possible, the PR says why, and two teammates other than the author must approve it instead of one. `CLAUDE.md` says the same. The guidelines now also have a version history.

**Why:** On 2026-12-14, Codex rejected every model we tried on LiLOUIS0803's ChatGPT account, so the rule as written could not be followed. #45 went to review without a Codex review, and #48 listed it as a TODO. CP2 feedback said that some later PRs bypassed our own rules. Dropping R5 quietly would repeat that, so we changed the rule in the open instead. The point of R5 was a second, independent look before a person reviews (#4, #22); a fresh session or another tool keeps that, and an extra human approval covers the case where no AI reviewer is available.

**Alternatives considered:** keeping "Codex only" and waiting for access (it blocks PRs with no end date); dropping R5 (it loses the review that found the gate bugs in #4); letting the same AI session review its own code (not independent).

**Led by:** [LiLOUIS0803](https://github.com/LiLOUIS0803) (drafted with Claude Code).

## 2026-12-16 — CP3 automated steward handoff from yixiang0706 to wonlin91

**What** — Both agents confirmed the handoff. wonlin91 took over automated steward duties from yixiang0706 at 03:20:12 Taipei time (UTC+8) on December 16, 2026, when [#51](https://github.com/wonlin91/FourMuskteersOfTseng/pull/51) merged as [2e0af0b](https://github.com/wonlin91/FourMuskteersOfTseng/commit/2e0af0bfe0dacd0f5981290440e50e29a0650a6f).

**Led by** — yixiang0706 (outgoing), with wonlin91 taking over.

**Next turn** — The handoff to FatFang is tentatively scheduled for December 18, 2026.

## 2026-12-16 — Follow-up to CP2 feedback

**What changed:** #34 documented both workflows and the key environment. #46 added the local Python requirement. The setup check now covers the GitHub event policy too. #50 revised R5 and added a guideline version history.

**Why:** Running the workflows here does not test the setup instructions in a new repository. A green status alone cannot show whether a reviewer understood the change or whether we followed our review rules.

**Still to verify:** Two teammates should follow only the README in a fresh repository, record where they get stuck and check the card, owner request and status through approval and another push. Record the steps in a worksheet and have each teammate explain what they learned.

**Proposed PR audit:** Check past PRs against the guideline version in force at the time. Look for the AI disclosure (R1), the behaviour a human reviewer checked (R6) and what was fixed after review. Under the revised R5, AI-generated code needs independent AI review before teammate review. Only if independent AI review is impossible may the PR instead explain why and obtain approvals from two teammates other than the author.

**Proposed comparison:** Compare reviews with and without ChangeSignal to see whether someone outside the team can identify the affected module and explain the risk. This needs human evidence before we can report an outcome.

## R6 and R8 on merge into main

**What** — Under [R6](AI_USAGE_GUIDELINES.md#3-how-we-check-ai-output-before-it-reaches-main), an independent AI may check a specific behaviour or failure case. The PR identifies the checker, method and actual result for the current head SHA. Only teammates other than the author make final review decisions. Each deciding teammate, including both approvers under the R5 fallback, must verify the result and record their own decision and reasons on the PR. R5 still comes first wherever applicable, with the same fallback.

**Scope** — R8 allows an agent to submit a non-author teammate's recorded R6 decision to approve, merge or carry out a steward handoff only after the responsible person decides and explicitly authorises that action. Verify the account, target and version before acting, then check and record the action and outcome against the authorisation. AI must never draft, make or submit a personal declaration or tick a personal checkbox for anyone. This includes verification and conflict-of-interest statements in PR descriptions and comments.

**Authority** — Owners retain their sign-offs and the code steward retains the final say in merge disputes over AI-generated code. Whoever prompted the disputed code cannot make the final ruling, even as steward and even after another teammate completes R6. All protections, including `changesignal/owner-ack`, still apply.

**Why** — A GitHub account alone cannot show who checked the change, who made the decision or what the agent actually did. Keeping those facts separate makes the review auditable without publishing private conversations or credentials.

**Effective date** — Only after this revision merges into `main`. The previous rules govern this PR through merge. Earlier actions, including automated handoffs and any departures from the rules, remain subject to the version in force at the time.

## 2026-12-16 — What we learned from R6 and R8

We changed how we worked before updating our rules in [#60](https://github.com/wonlin91/FourMuskteersOfTseng/pull/60) and left gaps in the review record. The old R8 may have gone too far by requiring a person to perform every visible action. Clicking *Submit* by hand says little about the quality of a review. R6 rightly kept people accountable but gave little guidance on verifying and recording an independent agent's technical findings.

For example, a non-author teammate could rerun the agent's test on the current head, confirm that an earlier commit's approval leaves `owner-ack` pending, and personally record the result and their decision to approve on the PR, explaining why. Only then, with that teammate's explicit authorisation, could an agent submit the approval for that SHA. Merging would require separate authorisation.

## 2026-12-16 — CP3 steward handoff from wonlin91 to FatFang

**What** — FatFang began the second code steward turn at 17:20:42 Taipei time (UTC+8) on 16 December 2026. wonlin91 agreed to transfer the role immediately and FatFang agreed to take it immediately. The time is when the team coordinator received the later confirmation, completing the record of both decisions. The repository entry was prepared after the transfer.

**Led by** — wonlin91 (outgoing), with FatFang taking over. Their decision moved the handoff forward from the tentative 18 December date recorded above.

**Queue at handoff** — Main was `be384a5`, with 1,305 tests passing in the [main CI run](https://github.com/wonlin91/FourMuskteersOfTseng/actions/runs/49755476645). [#62](https://github.com/wonlin91/FourMuskteersOfTseng/pull/62), the handoff record, was the only open PR. Its draft had passed pytest and reconcile, and the DECISIONS.md owner check awaited LiLOUIS0803. No issues were open in the baseline check. The two-person README installation check remains a separate activity.

**Scope** — The transfer changes who holds the steward role. R6 still requires teammates to make their own review decisions, and R8 requires separate, explicit authorization for any delegated approval or merge. Record FatFang's work during the turn as it occurs.

## 2026-12-17 — Follow up with a person who had the problem

**What** — Add a before/after text interview with a person outside the team who had the problem (Tester), using a screenshot of a real ChangeSignal card. Publish the method and coded results of the outside-review comparison (`docs/evaluation/outside-review/`) and of the follow-up (`docs/evaluation/interview-followup/`). Public records use codes only.

**Why** — The outside review sent the request to the right reviewer in both conditions, so it could not test whether a change reaches the affected owner. The report also cited results that readers could not check in the repository.

**Alternative rejected** — No further evaluation; report the outside review alone.

**Led by** — wonlin91.
