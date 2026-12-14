# howtoai-dev

## Contents

- [What it is](#what-it-is)
- [What is in this version](#what-is-in-this-version)
- [Where it keeps data](#where-it-keeps-data)
- [Install](#install)
- [Attribution](#attribution)

## What it is

A software-development process for Claude Code: plan (light or full), user acceptance, build, and then only the steps you pick (test, review with human review, deploy), with tests first when you choose it at acceptance, and a learn loop that improves the process and a workbook per language and tool. The design is in the HowToAI plan doc "Developer plugin: requirements and plan". The stage skills arrive phase by phase; this README lists what exists now.

## What is in this version

Version 1.0.0 holds the install procedure, the plan, test, build, review, learn, and deploy stages, two safety hooks, the foundations, the workbooks, and the library:

- `dev-plan` - the entry point: the install's line in your `AGENTS.md` starts every code change with it, and you can also say "plan <your change>". It first asks whether the change takes the light path (a short plan with no reviewer subagents, approved in chat, for a simple change) or the full one. It sizes the change Small, Medium, or Large from the code, asks the open decisions top-down with recommendations, drafts a plan with a Verification section, has the goldfish agents review it in a scored loop, splits large work into standalone work items (Markdown, Jira, GitHub Issues, or Azure DevOps, created only after you approve the list), and asks for your approval on a plan page.
- `dev-test` - tests and safe test runs, only when you choose them: when you choose tests first at the plan's approval it turns each Verification criterion into a test and proves it fails before any code; when you pick test after the build it writes the tests against the built code; after the build it classifies every database, queue, API, and server the tests could reach (only the files its entry points load; production refuses the run, unknown targets are listed as notes), runs the project's own test commands, finds flaky tests, uses a throwaway Docker container only after you approve it, and rewrites the Latest run section of each `TESTING.md`.
- `dev-build` - the build stage: right after the plan's approval (or once the tests fail, when you chose tests first), it writes the smallest change that meets the plan (a reuse-first ladder: skip what is not needed, reuse existing code, the standard library, or an installed dependency before writing new code), follows the workbook rules, traces every changed hunk to an acceptance criterion, test-map row, or Verification row, and passes a gate of your lint, format, and type-check commands (then the work item's tests, when they were written first). It leaves `build-<n>.md` with a Skipped or unchecked footer for review, never edits tests or CI, never adds a dependency without asking, and commits nothing. Then it asks once which of test, review, and deploy to run; only those run, and none ends the change. It also applies review findings you mark fix now.
- `dev-review` - the review stages: context-free goldfish reviewers check the built change, first against the plan and work items, then for correctness, tests and gate integrity, security, performance, and compliance with the workbooks and instruction files; a scorer and a verifier rate and challenge each finding; when you picked test it reruns the tests and adds temporary tests itself; `review-<n>.md` ranks the findings, with low-confidence ones, refuted ones, and ones on unchanged lines in an appendix. You then mark each finding fix now, later (a new work item), or decline, and fixes go back through `dev-build` (and `dev-test`, when you picked test) and a re-review. When you say a finding is wrong, it proposes the smallest fix to its own rules, after your approval.
- `dev-deploy` - deploys, releases, or rolls back an app to a target you name (a local Docker or Kubernetes cluster, a server, a cloud), with that target's own tools. No target is built in: the first deploy to one sets it up after your yes (it finds the existing deploy files and CLIs, gets `dev-workbook` to find or make each technology's workbook, and records the steps, rollback, and health checks in `AGENTS/state/deploy-targets.json`). Every run checks a gate, shows its plan with the rollback first, runs each production step only after your yes (the approval, with its exact command and a short expiry, is what lets `dev-safe-target` pass it), watches the run, checks the result, keeps a deploy log, and proposes fixes to its own rules when a step fails or you correct it. Its Pull request route drafts the PR title and description in the repository's own PR template (the template's path is the `pull_request.repos` setting; the file is read from the repository each time), the branch name, and the commit message, checks merge conflicts locally with `git merge-tree`, and stages files only when you ask; it never commits, pushes, or fetches. It works on its own in any workspace, and as the last stage of this process.
- `dev-learn` - the learn stage, after each human review: for the Critical, Major, declined, and repeated findings it names the stage that let each through, with quoted evidence, writes `learn-<n>.md` with the smallest fix at the lowest level that resolves it (a workbook or reference file first, then a goldfish, then a skill file only with proof that neither works), keeps the project lessons log `dev-plan` reads (a lesson leaves the log once its fix is applied or declined), lists where docs and code disagree, and hands each fix you approve to `dev-workbook`, the project's hook rules, or `skill-builder`.
- Hooks: `dev-test-first` (only test files change while a change whose user chose tests first is at stage tests-first; no CI edits during test stages) and `dev-safe-target` (denies commands and connector calls whose text holds a production marker, with a message naming the marker, the settings file that lists it, and how to change the list; asks before destructive commands and migration edits). `dev-test-first` acts only while a change is at a test or build stage; `dev-safe-target` applies your deny markers wherever the dev settings name them, and its destructive checks only in workspaces with project dev settings.
- `dev-library` - a local index of the workspace's docs and code: extractors turn C#, TypeScript and React, Python, SQL, Terraform, BPMN, Ocelot routes, pipelines, appsettings key names, and Markdown into parts joined by typed links (calls, routes, reads and writes of tables, topics, settings, workflow tasks), indexed by keyword with split code names, by meaning with a local model, and by exact name. It answers questions with file:line and doc page citations, and gives a change the docs, code, and links around the files it touches. It reads repositories from git at each one's `origin/HEAD`, never checks anything out, updates only on request, and keeps no settings values. Building the index costs no AI tokens.
- `dev-core` - an internal skill with the settings and their setup, the plan folder script (`state.json` per change, `AGENTS/plans/INDEX.md`), the document templates, and `findings.py`, which tallies review findings.
- `dev-workbook` - the keeper of technology documentation: one workbook per language or tool, in a fixed format with stable statement IDs and three layers (base, user, project), each statement tagged, with `workbook.py` (open, resolve, validate, propose, skeleton, audit, check-skills). It is the one way agents read workbooks: every MUST rule on load, and the rest by tag search. `AUDIT.md` holds what an install must leave true, checked by the install and by `skill-audit`. It ships base workbooks for C#, .NET, Docker, and Terraform written from their official documentation, and a small Python one of rules found in use, each with its source.
- Plan-review agents with no conversation context ("goldfish"): `goldfish-comprehension`, `goldfish-zoom-out`, `goldfish-critic`, `goldfish-readiness`. Each starts from its own viewpoint but reports every problem it finds and marks what lies outside the change; `dev-plan` sorts them and brings findings outside the change to you.
- Code-review goldfish: `goldfish-spec`, `goldfish-correctness`, `goldfish-tests`, `goldfish-security`, `goldfish-performance`, searching wide the same way.
- `goldfish-compliance`, in both reviews: checks the change against the workbooks and the workspace's instruction files (AGENTS.md, CLAUDE.md, README, CONTRIBUTING), and whether those files are out of date, against the code and against official docs online or through documentation connectors (read-only).
- `goldfish-scorer` (confidence score per finding) and `goldfish-verifier` (tries to refute Critical and Major findings).

## Where it keeps data

- `<workspace>/AGENTS/plans/` - one folder per change (plans, test maps, test run reports, build records, review docs) and `INDEX.md`. The plugin never deletes anything there; clean up old changes yourself.
- `<workspace>/AGENTS/settings.json` - project settings; `~/.claude/howtoai/dev-settings.json` - your defaults across projects. No secrets are stored.
- `<workspace>/AGENTS/workbooks/` - the project's own workbook statements; `~/.claude/howtoai/workbooks/` - yours across projects. Both are written only after you approve a statement.
- `<workspace>/AGENTS/test/<repository>/<entry point>/TESTING.md` - the testing notes, one per repository and test entry point, shared in Git next to their helper files and never in your code's repositories: you own the base part; `dev-test` rewrites only its Latest run section. `<workspace>/AGENTS/test/TESTING.md` is the index linking them all.
- `<workspace>/AGENTS/state/dev-library/` - the `dev-library` index and its run log, out of Git; `<workspace>/AGENTS/library/` - its project knowledge, such as test questions.

## Install

Ask your agent to follow [INSTALL.md](INSTALL.md). It checks the dependencies (the `howtoai` plugin for `skill-builder` and `grilling`, Python 3.10 or later, git, and the tools your choices need), asks whether to keep the plugin in workspace files under version control (dev mode) or install it normally, and then asks every per-user and per-project decision:

- the tracker for work items: Markdown files, Jira, GitHub Issues, or Azure DevOps Boards;
- the plan format, where plans are shown for approval: an artifact, an HTML file, the Markdown plan itself, or a parent item in the tracker;
- allowed test targets and production markers, test and gate commands, and throwaway Docker targets;
- workbooks for each technology and code-project version, and an optional deploy target.

It writes only settings, workbooks, deploy targets, links, and an install record, each after your yes, and ends with a double check by `skill-builder`. [docs/install-index.md](docs/install-index.md) lists every install requirement, the files that read it, and what to change when a client needs an option that is not there yet.

The plain plugin install, without the setup, is:

```bash
claude plugin install howtoai@howtoai-mods
claude plugin install howtoai-dev@howtoai-mods
```

## Attribution

`dev-plan` takes ideas, not text, from [obra/superpowers](https://github.com/obra/superpowers) (MIT), [automazeio/ccpm](https://github.com/automazeio/ccpm) (MIT), and Anthropic's `feature-dev` plugin (Apache 2.0, the three architect stances). `dev-test` and the hooks take ideas, not code, from obra/superpowers (test-driven development), [nizos/tdd-guard](https://github.com/nizos/tdd-guard) (MIT, an edit guard judged against the test state), and [a-abdellatif98/db-migration-guard](https://github.com/a-abdellatif98/db-migration-guard) (MIT, risk tiers for migrations and a confirm marker), rewritten as standard-library Python with no model calls.
