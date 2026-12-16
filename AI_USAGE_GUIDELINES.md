# AI Usage Guidelines — Group 10 (ChangeSignal)

The R6/R8 revision takes effect when it merges into `main`. The 2026-12-14 rules apply through that merge. Audit each action under the version in force at the time. Each PR records the evidence for its checks. See the version history below.

## 1. Which AI tools we use, for what, and not for what

| Tool | We use it for | We do not use it for |
|---|---|---|
| Claude Code, Codex, ChatGPT (coding assistants) | Drafting code, tests and docs from our spec or issue, explaining unfamiliar code and carrying out explicitly authorised GitHub actions (R8) | Deciding approvals, merges or handoffs, making personal declarations for others, inventing a teammate's review or adding reasoning no team member agreed to in DECISIONS.md |
| A different tool from the one that wrote the code, or a fresh session with only the diff and issue and no access to the author's conversation | Reviewing AI-generated code before a teammate reviews it (R5) and providing technical evidence for a teammate's review (R6) | Making the teammate's decision or claiming a human verified the result |
| Claude API inside ChangeSignal (`claude-opus-5-5`) | Drafting the impact card text: what changed, what might break, checks for the owner | Deciding who must sign off or whether a PR can merge: that is rule-based (`modules.yml`) and human (owner approval) |

## 2. How we document AI use

- **R1. Every PR fills in the template's "AI assistance" section** (tool and model, what it generated, the instruction, what the author changed afterwards) **and ticks only the "How I checked it" boxes that are true**, saying why for any it leaves empty. "None" is a valid answer. A footer such as "Generated with Claude Code" does not count, and neither does an untouched template.
- **R2. Commits containing AI-generated code carry a `Co-Authored-By:` line** naming the AI.
- **R3. If an AI suggestion changed our approach**, it gets a DECISIONS.md entry whose "Led by" names the person who decided.
- **R4. Any change to `changesignal/prompts/`** includes before/after results from the prompt test suite (`evals/`) in the PR.

## 3. How we check AI output before it reaches `main`

- **R5. AI-generated code gets an independent AI review before a teammate reviews it**: by a different tool from the one that wrote it (for example Codex for code written with Claude), or by a new AI session that has not seen the author's conversation and is given only the diff and the issue. The PR lists what that review found, what was fixed and what was not (with the reason). **If no independent AI review is possible, the PR says why, and two teammates other than the author must approve it instead of one.**
- **R6. Only teammates other than the author make final review decisions.** An independent AI may do the technical review. Record at least one specific behaviour or failure case on the PR, how it was checked, who or what checked it and the actual result for the current head SHA. Each deciding teammate, including both approvers under the R5 fallback, must verify the result and record their own decision and reasons on the PR. AI cannot decide approval or claim human verification. R5 remains a separate, earlier step wherever it applies.
- **R7. If a PR changes how ChangeSignal is installed, configured or run, the README is updated in the same PR, with a check a new user can follow** (for example: "after the owner approves, the commit goes from pending to success").
- **R8. An agent may perform visible GitHub actions only within explicit, recorded authorisation from the person responsible.** This covers opening or closing PRs and issues, requesting reviews, inviting collaborators, submitting a non-author teammate's recorded R6 decision to approve, merging and carrying out a steward handoff. The responsible person decides first and remains accountable. Approval alone never authorises a merge.
  - AI must never draft, make or submit a personal declaration or tick a personal checkbox for anyone. This includes verification and conflict-of-interest statements in PR descriptions and comments.
  - Before each action, check the signed-in account, repository, target, action and current version (PR head SHA where applicable) against the authorisation. Stop if authority is unclear or anything differs. Never self-approve or bypass branch protection, required reviews or `changesignal/owner-ack`.
  - Verify the result on GitHub. On the PR or a linked record, identify who authorised what, the target and version, the agent and account used, what actually ran and its outcome. Keep credentials and private conversations out of the record.
- **R9. API keys live only in the `LLM_API_KEY` GitHub environment (limited to `main`) or a local `.env` listed in `.gitignore`**; never in chat, prompts, PRs, commits or plain repository variables.

## 4. When we disagree about AI output

The **code steward** has the final say on whether AI-generated code is good enough to merge. Whoever prompted the disputed code cannot make the final ruling, even as steward and even after another teammate completes R6. CI must pass, the team must follow R5 and each deciding teammate must meet R6. Required owners still decide their own sign-offs on the current head. Delegating an action (R8) changes none of these responsibilities. A vote is not evidence. The decision and its reason go in one sentence in DECISIONS.md.

## Evidence behind these rules

- **Slide-4 numbers** for the 16 PRs opened since 2026-11-10 and merged: mostly AI-generated 13/16 (the other 3 do not say); explainable by someone else 13/16 (approval by a non-author with a written comment of 80+ characters); saying what the AI did 11/16. The 5 that did not: #4 (footer only), #10, #19 and #20 (template left empty), #24. → **R1**
- **Week 12 review, A4:** Group 21 found that merged #26 left "I read every line" and "tests pass" unticked although the description reported the test results. → **R1** (tick what is true, explain what is not)
- **#22:** after two Codex reviews, 陳苡翔's human review found that the two workflows could overwrite a newer `owner-ack` verdict with an older one, which would let a PR merge without the owner's approval. → **R5 and R6** (AI review first, but never instead of a person)
- **#4:** three Codex rounds found ways the gate could turn green without the owner, which the passing tests missed. → **R5**
- **Week 12 review, finding 1 (issue #28):** our README's install list omits `changesignal-review.yml`, so an owner's approval would not recompute `owner-ack`; checking it, we also found the README does not explain the `LLM_API_KEY` environment. → **R7**
- **#7:** opened by an AI-assisted workflow before review, on top of an unmerged PR; it requested three teammates' reviews and had to be closed. → **R8**
- **2026-11-23:** the key had been stored as a plain environment *variable*, so the workflow could not read it as a secret and teammates could see it. → **R9**
- **2026-12-14 (#45, #48):** Codex rejected every model we tried on LiLOUIS0803's ChatGPT account (gpt-6.3-astra, gpt-5.4-mini, gpt-5.3-codex-spark), so R5 as written ("Codex review") could not be followed. #45 went to review without it, and #48 still listed it as a TODO. → **R5 revised**: any independent AI reviewer counts, and when none is available the PR says so and needs a second human approval.

## Version history

| Version | What changed | Why |
|---|---|---|
| Week 3 | Not kept in the repository | We have no copy, so we cannot show what changed from it |
| 2026-11-24 | First written version, R1–R9, rewritten from Week 12 evidence (PR #31) | Week 12 cross-team review and the slide-4 PR count (evidence above) |
| 2026-12-14 | R5: an independent AI review no longer has to be Codex; fallback is two human approvals | Codex unavailable (evidence above) |
| R6/R8 revision on merge into `main` | R6 allows independent AI technical checks with human verification. R8 allows explicitly delegated GitHub actions. | Keep checks, decisions and actions traceable (see [DECISIONS.md](DECISIONS.md#r6-and-r8-on-merge-into-main)) |

**Previous R6 and R8 (in force through the merge of this revision)**

> **R6. An AI review never replaces the human one: the approving teammate names at least one behaviour or failure case they checked** (not only "LGTM" or "tests pass").
>
> **R8. A person, not an AI agent, performs every action other people see or are notified about**: opening or closing PRs and issues, requesting reviews, inviting collaborators, merging.
