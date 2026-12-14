# Route: pull request

Done: the PR title, the description filled into the repository's own PR template, the branch name, the commit message, and a local conflict report, all drafts; the files staged only when the user asked. Entered from [SKILL.md](../SKILL.md#routes) when the user asks to draft a PR, a commit message, or a branch name, to check conflicts, or to stage a change, and when `dev-review` offers it for an accepted change. You never commit, push, create a branch, fetch, or open or comment on a PR: the user does each of those.

## Find the repository and its template

1. **The change.** Inside the dev process, read the change folder: `plan.md` (Goal, Decisions, Out of scope), `ticket.md` when present, the latest `build-<n>.md` and `test-run-<n>.md`, and the latest `review-<n>.md` with its choices. On its own, ask the user what the change is when the diff does not say.
2. **The repository and the PR's files.** The git repository that holds the changed files; one PR per repository. Several repositories: draft one set per repository and say so. The PR's files are the branch's commits since the base (`git diff --name-only <base>...HEAD`) plus what is staged. When the plan's files include one that is in neither (for example a doc page left unstaged or untracked), name it in the report and ask whether it belongs in the PR; never stage it unasked.
3. **The base.** `git -C "<repo>" symbolic-ref --short refs/remotes/origin/HEAD` (for example `origin/dev`). When it is missing, ask which branch the PR targets.
4. **The template.** `DEVCORE settings --workspace "<workspace>"`, its `pull_request.repos`: the entry whose `path` is this repository. Read its `template` file from the working tree, as it is now. No entry: there is no team template; draft with the two sections `## Short description` and `## Ticket link`, and say that no template was found and that a `pull_request.repos` entry adds one (`dev-core`'s Setup route writes settings). An entry whose file is missing: stop and ask; never guess the template or use an older copy.

## Draft the texts

1. **Title:** one line under 80 characters, saying what the change does in the team's words, in the style of the base branch's recent PR titles: the subjects of its merged PRs (`git log <base> -20 --format=%s --grep "^Merged PR"` for Azure DevOps, `--grep "^Merge pull request"` for GitHub), not its plain merge commits.
2. **Description:** copy the template exactly, every heading, line, and checkbox, and replace only its placeholders (text like `<< REPLACE WITH DESCRIPTION >>`):
   - **Description placeholder:** a one-line summary; then bullets on what changed and why, one per part (a table, a trigger, a view, a doc page); a **Before release** bullet for each step the team must do (a setting to check, a switch after the deploy), from the plan's runbook or Verification; and one line on how it was tested, from the latest test run, naming what was not run or left out of the PR.
   - **Link placeholder:** the ticket's URL from `ticket.md` or the plan; ask when there is none.
   - **Any other placeholder:** fill it from the change, or ask; never leave one in the text.
   - Leave every checkbox unticked: the people the checklists name tick them. Add no section the template does not have. End with the attribution line the harness gives for pull requests, if any.
   - State only what the diff, the plan, and the test records show; files left out of the commit (local tests, drafts) are not described as part of the PR.
3. **Branch name:** the current branch when it is not the base and names the ticket; else `<prefix>/<ticket id>-<short-name>`, with the prefix the repository's branches use for this kind of change (`git branch -r`, for example `feature/` or `bugfix/`).
4. **Commit message:** when the change is already committed on the branch, say so with its hash and subject and draft none (an earlier draft stays as it is; the user may amend with it). Otherwise a subject under 72 characters, a blank line, then the body wrapped at 72: what changed and why, one bullet per part, then the ticket link and the attribution lines the harness gives for commits.
5. **Save** inside the dev process as `<change folder>/pr-description.md` (the title as its first line, `Title: <title>`, then a blank line and the description) and `<change folder>/commit-message.txt` when one was drafted, replacing earlier drafts after saying so; on its own, give both in chat.

## Check for conflicts

`DEPLOY conflicts --repo "<repo>" --base <base>`, with `--working-tree` only when the change is neither committed nor staged. It merges the branch's commits and the staged change into the base in memory and changes no branch, index, or tracked file. Report `conflicts` (files that would conflict), `both_changed`, `behind`, `base_fetched`, and `left_out` (files the check did not include) when it names a file of the change. The base is as last fetched: when `base_fetched` is older than today or missing, say so and give the user `git -C "<repo>" fetch` to run; never run it yourself.

## Stage, only when asked

`git -C "<repo>" add -- <files>`: the files the user names, or the change's own files; never `git add -A` or `.`, never an untracked file that is not part of the change, never a file the user left out. When the project file lists a file the user left out, say so before staging. Show `git -C "<repo>" status --short` afterwards.

## Report

One message: the title; the paths of the drafts, or the existing commit's hash and subject; the conflict result in one line (clean, or the conflicting files) with `behind` and the fetch date; what was staged, or "nothing staged"; and the commands the user runs next, each in its own code block (commit with `-F` and the commit-message file when nothing is committed yet, `rebase <base>` when behind, push, then open the PR with the description). Skip the Deploy route.
