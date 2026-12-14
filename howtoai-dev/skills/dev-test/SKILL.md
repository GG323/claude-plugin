---
name: dev-test
description: Writes the tests for an approved howtoai-dev plan (unit, integration, and end-to-end tests from the Verification section and work items, plus characterization tests for untested code next to the change) - before any code with a red check when the user chose tests first, or after the build when the user picks test - later runs the suite safely - classifies every database, queue, API, and server the tests could reach, refuses production, uses a throwaway container when no allowed target fits, reruns failures to find flaky tests, and regenerates the Latest run section of its TESTING.md notes in AGENTS/test. Stages 3 and 5 of the howtoai-dev process, each only when the user chooses it. Use when asked to write tests first for a dev plan, to write or run the tests for a built change, run or rerun the tests for a change, check which environments tests would hit, or refresh TESTING.md.
compatibility: Needs Python 3 (standard library only) and the dev-core and dev-workbook skills from the same plugin; Docker only for throwaway targets. The test-first and safe-target hooks run in Claude Code when the howtoai-dev plugin is installed; elsewhere the same rules apply as instructions only.
---

# Dev test

## Goal

Stages 3 and 5 of `howtoai-dev`, each run only when the user chose it. **Write**: every Verification criterion, acceptance criterion, and "must not change" entry becomes a test, mapped in `<change folder>/test-map.md` (or `test-map-<n>.md` per work item); after `dev-plan`'s approval, when the user chose tests first, the tests come before any code and are proven to fail for the expected reason; after the build, when the user picked test and no tests were written first, they are written against the built code with no red check. **Run** (after `dev-build`, when the user picked test): the suite runs through the project's own entry points, only after every target it could reach is classified by evidence and none is production. Every run, the red check included, leaves `<change folder>/test-run-<n>.md` and a regenerated Latest run section in each affected `TESTING.md` under `AGENTS/test/`; a repro run, which `dev-plan` asks for before the plan, leaves only `test-run-<n>.md`. `dev-build` follows a red check; after a green run comes the next step the user picked after the build (review, then deploy), or `done`.

## Before you start

1. **Commands**, by path from this skill's folder (`python3 -I -B` instead of `py -3 -I -B` outside Windows):
   - `DEVCORE` = `py -3 -I -B "${CLAUDE_SKILL_DIR}/../dev-core/scripts/devcore.py"`
   - `WORKBOOK` = `py -3 -I -B "${CLAUDE_SKILL_DIR}/../dev-workbook/scripts/workbook.py"`
   - `TARGETS` = `py -3 -I -B "${CLAUDE_SKILL_DIR}/scripts/targets.py"`
   - `RESULTS` = `py -3 -I -B "${CLAUDE_SKILL_DIR}/scripts/results.py"`
   - `TESTINGMD` = `py -3 -I -B "${CLAUDE_SKILL_DIR}/scripts/testing_md.py"`
   - `EPHEMERAL` = `py -3 -I -B "${CLAUDE_SKILL_DIR}/scripts/ephemeral.py"`

   `"ok": false` carries the error, which you report before stopping that step. Without Python 3, stop and say the dev skills need it.
2. **The change:** the folder the user names, else the newest `<workspace>/<plan_folder>/INDEX.md` row at `tests-first`, `build`, or `test`. Read it with `DEVCORE state "<change folder>"`; never edit `state.json` by hand.
3. **Settings:** `DEVCORE settings --workspace "<workspace>"`. When `configured` is false, stop: the dev settings come from `dev-plan`'s Setup, because the allow and deny lists must exist before any test runs.
4. **Hooks.** Check every edit, command, and MCP call yourself first, as [Without hooks](references/safety-rules.md#without-hooks) lists; with the plugin installed, `dev-test-first` and `dev-safe-target` are a second layer. A denial or question from them is a rule working, not an error: follow its reason and never work around it (no other tool, no renamed file, no split command).

## Routes

"Stage" means the `howtoai-dev` stage in `state.json`.

| State or request | Route |
| --- | --- |
| Stage `tests-first`, or the user asks to write the tests first | [Write](routes/write.md) |
| Stage `test` with no test map, after a build that did not have tests first | [Write](routes/write.md) as tests after the build, then [Run](routes/run.md) |
| Stage `test` with a test map, a rerun asked by `dev-review` or the user, or "which environments would the tests hit" | [Run](routes/run.md) |
| Stage `build` and the user asks to run the tests | [Run](routes/run.md) as a progress run; the stage stays `build` |
| Stage `plan` and `dev-plan`'s scope stage asks for a reproduction | [Run](routes/run.md) as a repro run; the stage stays `plan` |
| Any other request at stage `plan` or `accept` | Stop: the plan is not approved yet; hand back to `dev-plan` |
| "Refresh TESTING.md" with no test run | [Run](routes/run.md) from [Start the run](routes/run.md#start-the-run), so the targets are classified and refused as in every run: the Latest run section only ever describes a real run |

Write calls Run for its red check; Run never calls Write.

## Core rules

Each rule's layers are in [references/safety-rules.md](references/safety-rules.md).

- **Production refuses.** Classify only the files the run's entry points load, never `testing.exempt_globs` folders. A production target or marker in them refuses the run. Write only to targets the allow list matches by evidence (host, database, profile, environment variable), in-memory or file databases, and containers this run created; an unknown target the loaded files name is listed in the report as a note and gets no writes from you.
- **Production markers.** Before any command or MCP call, check it against the settings' `environments.deny` markers; on a match, stop and ask.
- **Destructive commands** (drops, truncates, bulk deletes, down-migrations, resets) only on a throwaway container this run created; otherwise ask first.
- **Never read real secrets.** Read config files and `.env.test`, never `.env`, `.env.production`, a secret store, or a key vault. Never print, log, or write a secret, including into `TESTING.md` and the reports.
- **The project's own entry points.** Run the commands CI runs (`testing.entry_points`), never ad-hoc ones, and never edit CI configuration, test settings, or thresholds to make tests pass. Report a missing or broken CI entry point instead of fixing it.
- **No gate weakening.** Never skip, delete, loosen, or mark as expected-to-fail a test or assertion unless the plan approved it; report it instead.
- **Tests, not code.** In the Write route only test files, test data, and the change folder change; product code is `dev-build`'s (after the red check, when the tests come first).
- **Synthetic data, no real side effects.** Seed generated data; email, SMS, payments, and webhooks go to catchers or a provider's test mode.
- **Numbers from scripts.** Targets, result counts, flaky tests, and staleness come from `TARGETS`, `RESULTS`, and `TESTINGMD`, never from your own reading of the output.
- **Local only.** Throwaway targets are local Docker containers, created after approval and always removed; none without Docker, and no remote test servers or cloud resources. Nothing else is written outside the repository, the change folder, and the testing notes.
- **Testing notes in `AGENTS/test/`.** Each repository and test entry point has one `TESTING.md` in `<workspace>/AGENTS/test/<repository>/<entry point>/` (shared in Git; no repository folder when the workspace is itself the repository and an entry point holds the tests, and no entry point folder for tests no entry point's folder holds), with the helper files its base part links next to it; `TESTINGMD path` names it, also for code in a git worktree. The top-level `AGENTS/test/TESTING.md` is the index linking every notes file; `TESTINGMD update` rebuilds its link list, and `TESTINGMD index --workspace "<workspace>"` does so alone after a notes file is moved or removed; the text around the list is the user's. Never write a `TESTING.md` or a helper file into a product repository.
- **Deploy scripts are reused, not copied.** A script that builds, starts, stops, or seeds the app belongs with the workspace's deploy scripts in `AGENTS/deploy/`: link the one there from Scripts and files. When none fits, propose it, and after the user's yes hand it to `dev-deploy`, which makes it in `AGENTS/deploy/`; never write it yourself, and never as a copy in `AGENTS/test/`.
- **A new `TESTING.md`**, base part included, only after the user approved it.
- **State** goes through `DEVCORE`: each run as `append.test_runs`, each container as `append.ephemeral`, each workbook use as `append.receipts`, and the stage (`build` after a red check, the next step picked after the build after a green run, `build` after a red run).
- **Chat:** one line per step, every question as its own message, no raw JSON. The closing report gives the result, failures with their reading, flaky tests, what was created and removed, and the next stage.

The hooks run only in Claude Code with the plugin installed; elsewhere these rules hold as instructions only. Config overrides made in test code are invisible to `TARGETS` and count as not seen. Process lessons go to `dev-learn`, and technology facts to `dev-workbook`.

## Verify the output

Before the closing report (a refused or repro run checks only the report, state, and tear-down; it keeps its stage and skips `TESTING.md`):

- After Write: `test-map.md` has one row per Verification criterion, acceptance criterion, and "must not change" entry, and no `{placeholder}` left; written after the build, its Red result cells say `after the build: no red check`.
- `test-run-<n>.md` figures match the `RESULTS` output, and its Targets table matches the `TARGETS` output.
- `TESTINGMD check --workspace "<workspace>" --dirs <affected test folders>` returns `"passed": true`, or lists only folders whose new `TESTING.md` the user has not approved yet; name those in the closing report as waiting for approval.
- `EPHEMERAL down --run-id <run id>` ran (`docker_missing` counts as nothing to remove), and `DEVCORE state` shows each ephemeral entry as `removed` or `left` with the reason, the run, and the new stage.

## Common failures

| Symptom | Fix |
| --- | --- |
| A run is refused by a config file no test of this run loads | Check that `--entry-point` names only the entry points this run starts; when the file is still in scope (a referenced project loads it), treat it as below |
| A base config file with a production connection string refuses every run (the tests override it in code) | Ask the user for a test-scope override (`appsettings.Test.json`, `.env.test`) or an allow-list item; never run anyway |
| A test file you are about to edit does not match `testing.test_globs`, or the hook denies it | Check the path against `testing.test_globs` before the edit, with the hook as a second layer; on no match, ask the user to extend `testing.test_globs`; never rename to dodge it |
| Results show 0 tests | Add the logger option the workbook names (for example `--logger trx`) to the entry point's `results`, with the user's confirmation |
| A container is left after a failed run | `EPHEMERAL down --run-id <id>`, then `EPHEMERAL sweep` |

## Feedback

Changes to this skill go to `skill-builder`; lessons about a change's process go to `dev-learn`. Without `skill-builder`, agree the change with the user first and keep it small.
