# FourMuskteersOfTseng
Final Project of "Ai-in-the-loop in Software Project Cycle". A course opened in NYCU in 2026.

## ChangeSignal

A GitHub Action for small module-based teams. When a pull request changes code owned by another member, ChangeSignal:

1. finds whose module is affected, using `.changesignal/modules.yml`;
2. posts an **impact card** on the PR (what changed, who may be affected, the author's reason);
3. requests the affected owners as reviewers and keeps the `changesignal/owner-ack` status **pending** until every affected owner approves the current commit.

> Status: working prototype. Owner detection, the merge gate, caller detection (possible callers are suggested reviewers) and the AI-written card text (optional, needs an API key) work. Design rationale, evaluation report and merge-day record: [`docs/`](docs/).

### Try it (two people)

1. **Author:** on a new branch in this repository, change a file owned by someone else (see `.changesignal/modules.yml`), e.g. `changesignal/card.py`, and open a PR.
2. Within about a minute the impact card appears, the owner is requested as reviewer, and `changesignal/owner-ack` shows *pending*.
3. **Owner:** review and approve the PR. The status turns *success*.
4. Pushing a new commit sets the status back to *pending* until the owner approves again.

Both ChangeSignal jobs skip PRs from forks. Use a branch in the same repository.

### Set it up in your own repository (for reviewers and TAs)

You need **two GitHub accounts**: an *author* who changes code and an *owner* who owns the module that gets changed. The author cannot approve their own PR, and ChangeSignal skips modules owned by the PR's author.

1. **Create a public repository** and add the second account as a collaborator with **write** access (the invitation must be accepted). A public repository avoids plan limits on environments; this project's own repository is public.
2. **Copy these files** from this repository into yours:
   - `changesignal/` (the whole folder)
   - `requirements.txt`
   - `.github/workflows/changesignal.yml` (PR events: posts the card, requests owners, sets the gate)
   - `.github/workflows/changesignal-review.yml` (review events: recomputes the gate after an approval)
   - `.changesignal/modules.yml`

   You need **both** workflow files. Without `changesignal-review.yml`, nothing recomputes the status when the owner approves, so `changesignal/owner-ack` stays *pending* until some later PR event (for example the next push).
3. **Edit `.changesignal/modules.yml`.** Replace our owners with your two usernames and our paths with paths that exist in your repository. Two modules with different owners are enough; the syntax (folders, files, `*` / `**` patterns) is explained in the comment at the top of the file. Example:

   ```yaml
   modules:
     - name: backend
       owner: account-a        # GitHub username, must be a collaborator
       paths: ["backend/"]
     - name: frontend
       owner: account-b
       paths: ["frontend/"]
   ```

   Add one small file under each folder (for example `backend/app.py` and `frontend/app.py`) so there is something to change. A malformed map makes the status fail with a short message that names the module and the field.
4. **Put all the files from step 2 on the default branch (`main`)** before opening the test PR. Follow your repository's merge rules. Check that Actions is enabled.

   **Check the event policy.** GitHub [blocks `pull_request_target` by default](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target) in public repositories without an applicable event policy. This default excludes private and internal repositories. An existing policy can still restrict events. The block can affect even a same-repository PR.

   - The `ChangeSignal` workflow runs trusted code from `main` with `contents: read`, `pull-requests: write`, `statuses: write` and an optional secret. It posts the card and status and requests reviewers. Use only trusted collaborators. Keep the fork check and treat `pr-head/` as data only. Never install dependencies from it or run its code in this job.
   - **Repository admin:** check [Settings → Actions → Policies](https://docs.github.com/en/actions/how-tos/administer/control-workflow-execution). If the event is already allowed, leave the policy alone. If only the default blocks it and you accept the risk, create a named **Active** policy targeting only `.github/workflows/changesignal.yml`. Under **Restrict events**, allow `pull_request_target` and save. **Evaluate** only reports what would be blocked. Leave the default token permissions alone. If a custom policy blocks the event, stop and have its owner review it. A repository rule cannot override an organization or enterprise restriction.
   - Keep `pull_request_review` allowed for `.github/workflows/changesignal-review.yml`. That workflow comes from the PR merge commit, checks out ChangeSignal from the base commit and uses no AI key. Review any edits to it carefully.
5. **(Optional) Turn on the AI summary.** In *Settings → Environments*, create an environment named `LLM_API_KEY` (the workflow references it by that name), set *Deployment branches* to the default branch only (`main`), and add an environment **secret** (not a variable) named `LLM_API_KEY` containing an Anthropic API key. Review all workflows that can use this environment on `main`. Never put a key in the repository, a PR or the README. Without a key you still get a rule-based card with an AI summary unavailable notice. Optional repository variable `CHANGESIGNAL_LANG` = `zh-TW` writes the card in Traditional Chinese.
6. **Author (account-a):** create a branch in the same repository, change `frontend/app.py` (the other account's module) and open a PR to `main`.
7. Wait for **ChangeSignal** in *Actions* to finish. On the PR, check for an *impact card* comment from `github-actions[bot]`, the owner requested as reviewer, and the status `changesignal/owner-ack` *pending* (`Waiting for sign-off: @account-b` in this example).
8. **Owner (account-b):** review the current commit and submit an *Approve* review. The `ChangeSignal review` run finishes and the status turns *success*. On the PR's *Commits* tab, verify that `changesignal/owner-ack` changed from *pending* to *success* on the **same commit** as in step 7. **Author (account-a):** push another change to the same file. Check that the new commit goes back to *pending* and needs a fresh approval.
9. **(Optional)** After step 8 works, you can require the `changesignal/owner-ack` status in branch protection or a ruleset for `main`. Requiring a missing status can block merges.

**If something does not work**

| Symptom | Likely cause |
|---|---|
| Event not allowed, no card | Check *Settings → Actions → Policy insights* for an active block on `pull_request_target` (step 4). After a fix, edit the PR description to trigger a new run. An approval alone does not write the card |
| No card or status | Check *Actions* for **ChangeSignal**. If absent, check Actions is enabled and the workflow is on `main`. If waiting or rejected, check the `LLM_API_KEY` environment allows `main` even without a secret. If failed, inspect the first failed step and its permissions |
| Status stays *pending* after approval | Check the required owner approved the current commit and **ChangeSignal review** ran successfully. Check its workflow file and `pull_request_review` policy. If the event was blocked, fix the policy first. Have the owner submit a new review on the current commit to test **ChangeSignal review**. A *Comment* review triggers it without replacing a valid approval. Editing the PR description only tests the main workflow, which can also pick up that approval |
| Status says "Cannot request @name (collaborator?)" | That owner is not a collaborator, or the username in `modules.yml` has a typo |
| Status says "Invalid .changesignal/modules.yml: ..." | Read the message; it names the module and the field to fix |
| Nothing happens for a PR from a fork | Fork PRs are skipped on purpose |
| Card says "AI summary unavailable" | No `LLM_API_KEY` secret (expected), the key was saved as a variable instead of a secret, or the API call failed. Owner detection still uses the rules |

### Develop

Needs Python 3.10 or newer (CI uses 3.11). The Action itself installs its own Python, so repositories that only use ChangeSignal do not need this.

```bash
python -m pip install -r requirements.txt pytest
python -m pytest -q
```

Prompt tests for the AI card (not in CI, real runs cost about US$1–2): see [`evals/README.md`](evals/README.md).

| File | What it does | Owner |
|---|---|---|
| `.github/workflows/changesignal.yml`, `changesignal/main.py`, `changesignal/github_api.py` | Action, flow, GitHub REST calls | 李秉倫 |
| `.changesignal/modules.yml`, `changesignal/modules.py`, `changesignal/callers.py` | Module map, owner and caller detection | 蔡旺霖 |
| `changesignal/card.py`, `changesignal/prompts/` | Impact card and LLM prompt | 陳苡翔 |
| `practice/`, `tests/`, `evals/` | Practice repository for user tests, test suites, AI prompt tests | 楊子枋 |
