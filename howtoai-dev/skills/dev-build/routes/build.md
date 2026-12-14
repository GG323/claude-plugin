# Route: build

Done: one work item's product code passes the gate (and its tests, when they were written first), every hunk is traced, `build-<n>.md` is written and checked, and the build is recorded; after the last work item, the user's choice of test, review, and deploy is recorded with the stage at the first step picked, or `done`. Entered from [SKILL.md](../SKILL.md#routes) at stage `build`, right after the plan's approval or, when the user chose tests first, after a red check.

## Start the build

1. **The work item:** the one the user names, else the lowest-numbered item in `wi` with no `passed` entry in `builds` whose `depends_on` items all have one. A change with no work items builds as `whole`: `--wi whole` for `BUILD`, and `"wi": null` in state.
2. **The build number** `<n>` is one more than the highest `n` in `builds`, stopped builds included.
3. **Inputs:** `wi/<wi>.md`, the test map (`test-map-<wi>.md`, else `test-map.md`) and the red-check report it names when the tests were written first, and the parts of `plan.md` the work item points to. Number the acceptance criteria `AC1`, `AC2`, ... in listed order; test-map rows are `T<#>` and characterization rows `C<#>`; with no test map, the rows of `plan.md`'s Verification table are `V1`, `V2`, ... in listed order. These are the only IDs a hunk can trace to; a `whole` build traces to `T` and `C` rows, or `V` rows when there is no test map.
4. **Library**, when the change folder has `library-picked.md`: read it. Before you change a method, table row, setting, or workflow element, run `dev-library`'s `usages` on its name (or `check` for a table, job, process, or setting) and look at every place it lists: a caller or a second copy (another BPMN file, a sibling script, a duplicate handler) the change must also reach goes into this build, traced to its criterion; one it must not reach is left as it is, with the reason in the build record.
5. Tell the user: "Building WI <wi>: <title> (build <n>)".

## Consult the workbook

1. `WORKBOOK resolve --workspace "<workspace>" --stage build --paths <the files the work item names or the plan's scope facts list, with their project files> --markdown`.
2. Record the receipt as returned: `DEVCORE state "<change folder>" --patch '{"append": {"receipts": <receipt>}}'`.
3. MUST and MUST NOT statements are rules for this build; the rest are weighed. Keep the IDs you apply for the record and the ladder's Source column.
4. A technology in `missing` pauses only the part of the build that needs it, while `dev-workbook` runs its Create with the user. Never write code for that technology from memory meanwhile.

## Set the gate

Skip this section when `build.gate` is not empty.

1. Find the gate commands from files only: the lint, format-check, and build or type-check steps of the CI files (`.github/workflows/`, `azure-pipelines.yml`, `.gitlab-ci.yml`), `Makefile` targets, and `lint` or `typecheck` package scripts. For a step CI lacks, take the check-mode command from the resolved Commands statements (for example `dotnet format --verify-no-changes`, `dotnet.commands.002`), pointed at the project the CI and tests use. For a compiled language, the build is the type-check. Never take a command that changes files.
2. Ask one question, "Save these as the build gate?", listing in run order "From `<file>`: `<command>`" or "From workbook `<statement ID>`: `<command>`" as the recommendation. The work item's tests are not in it; they run through `dev-test`.
3. After a yes, preview `DEVCORE setup --workspace "<workspace>" --values-file "<file>"`, with the JSON in a temporary file as `dev-core`'s Setup step 3 says, for example `{"build": {"gate": [{"name": "format", "command": "<command>", "source": "<.github/workflows/ci.yml: lint, or a statement ID>"}]}}` (`"cwd"`, relative to the workspace, only for a subfolder), and `--write` it after the user approves the preview; with a team `AGENTS/settings.template.json`, preview and make the same edit there, as `dev-core`'s Setup route step 3 says. Record: `DEVCORE state "<change folder>" --patch '{"append": {"approvals": {"what": "build gate", "by": "user", "reply": "<the user's reply, word for word>"}}}'`.

## Snapshot and baseline

1. `BUILD start "<change folder>" --n <n> --wi <wi>` records the working tree as it is, the failing tests included; nothing is committed or staged.
2. Run every gate command once, exactly as `build.gate` has it: `BUILD gate "<change folder>" --n <n> --label baseline --name <name> --command "<command>"`.
3. A baseline failure was there before the build: tell the user the command and its last output lines, and ask whether to go on with it marked as failing before the build, or stop. On a yes: `DEVCORE state "<change folder>" --patch '{"append": {"approvals": {"what": "continue with pre-existing gate failure", "by": "user", "build": <n>, "gate": "<name>", "reply": "<the user's reply, word for word>"}}}'`. Never fix a baseline failure the work item does not cover.

## Find the callers

Before changing an existing function, method, type, route, schema, or other contract, search for every use (the name, its interface and overrides, string references such as route names or serialized fields) for the Callers checked table. A caller the change would break is part of the work item: fix it, or stop and ask when that reaches beyond the work item. Callers a search cannot find (reflection, dynamic dispatch) go under Skipped or unchecked.

## Climb the ladder and edit

1. For each thing the work item needs, take the first rung of [the ladder](../SKILL.md#the-ladder) that fully works, as a Ladder decisions row (`L1`, `L2`, ...) with its source: a workbook statement, the reused code (`file:symbol`), `plan.md` or `wi/<wi>.md`, or `general`.
2. Edit only product code, following the MUST and MUST NOT statements and the code's own conventions.
3. A new package or dependency: ask, with what it gives over the lower rungs; without a yes, stay lower.
4. A test, test data, CI configuration, or lockfile path the approved work item names needs no question: the plan approval covers it. Record `{"approvals": {"what": "build may change <path>, named in WI <wi>", "by": "plan", "paths": ["<path>"]}}`; the script adds `"covers"`. Never record such a path as a new `"by": "user"` approval. For such a path the work item does not name, stop and ask; on a yes, record `{"approvals": {"what": "build may change <reason>", "by": "user", "paths": ["<path>"], "reply": "<the user's reply, word for word>"}}`. One reply that approves several items is one record whose `"what"` names them all.
5. A request during the build to tidy, rename, reformat, or add what the work item does not name: don't; say so in one line, offer it as a new work item, and note it under Open points.

## Trace every hunk

1. `BUILD hunks "<change folder>" --n <n>` lists every hunk since the snapshot, with its ID and class.
2. One Trace row per hunk: the hunk ID exactly as listed, the IDs it traces to, the ladder row, and one line on why it is needed.
3. Revert a hunk you cannot trace, or a `test` or `protected` hunk without a recorded approval, then list again. A `manifest` hunk needs the user's yes.

## Run the gate

1. Every gate command, in order: `BUILD gate "<change folder>" --n <n> --label after --name <name> --command "<command>"`.
2. When the change chose tests first (its stage history holds `tests-first`), then the work item's tests through `dev-test`'s Run route as a progress run; the stage stays `build`. Run them no other way, and never before that route's target check has a clear verdict (`ok`, or an answer that covers this entry point). Otherwise run no tests here: they run only if the user picks test in [After the build](#after-the-build); write "tests not run in the build: the user is asked after the build" under Skipped or unchecked.
3. On a failure, fix only your own hunks (or add the missing ones the work item needs, with trace rows), then rerun the whole gate (and the tests, when step 2 ran them). Count each round: `DEVCORE state "<change folder>" --patch '{"increment": {"build-<n>-fix": 1}}'`.
4. At `build.max_fix_rounds` without a green gate, stop: write the record with Result `stopped`, record the build as `stopped`, keep the stage `build`, and report what still fails and why, for the user to decide whether the plan, the test, or the design changes. Skip the rest of this section, [Record and hand on](#record-and-hand-on), and [After the build](#after-the-build).

## Record and hand on

1. When the build changed a version that a code project's files state (`TargetFramework`, a `FROM` tag, `required_version`), run `dev-workbook`'s Record a version route for that code project now, with the user's yes, before you write the build record. A recording the user declines goes under Skipped or unchecked.
2. Write `<change folder>/build-<n>.md` from `dev-core`'s [build template](../../dev-core/assets/templates/build.md) with the file tools (see `dev-core`'s [Plan folder contract](../../dev-core/SKILL.md#plan-folder-contract)): every section, the date and time from the system clock, the Gate table from the `BUILD gate` results and the test-run report, and the fix rounds used.
3. **Skipped or unchecked**, the footer `dev-review` reads: what was left out on purpose, what could not be checked, and any risk the reviewer must know. At least one line; never "none" when something was left out.
4. `BUILD check "<change folder>" --n <n>`. Fix every error and run it again (after a code change, the gate, and the tests when step 2 of [Run the gate](#run-the-gate) ran them, again too); report its warnings.
5. Record: `DEVCORE state "<change folder>" --patch '{"append": {"builds": {"n": <n>, "wi": <wi or null>, "route": "build", "result": "passed", "hunks": <hunks>, "fix_rounds": <rounds>, "report": "build-<n>.md"}}}'`; the stage stays `build`.
6. Close with the short report. While other work items are unbuilt, say which is next and go on with it in the same turn from [Start the build](#start-the-build) (through `dev-test`'s Write route first when the change chose tests first), unless a blocking question is open or the user said to stop after the build; skip [After the build](#after-the-build). Never ask whether to.

## After the build

Once no work item is left unbuilt.

1. When `DEVCORE state` already holds an approval whose `what` starts with `after build:` (an earlier build of this change), use it and ask nothing, unless the user now asks for other steps; then ask again as below.
2. Otherwise ask one question, worded for the user's level: "The change is built and passed the gate; nothing is committed. What next? Pick any of: **test** (`dev-test` writes the plan's tests, when none were written first, and runs them against safe targets only), **review** (`dev-review`'s cold reviewers check the change), **deploy** (`dev-deploy` to a target you name, each step after your yes), or **none** (the change is done)." Recommend, with a reason each: test when the plan's tests can run here (every target they need is local or on the allow list); review for a full-path plan; deploy only when the request asked for it; none when nothing else fits. Wait for the answer.
3. Record the answer, quoting it, with the picks in the order test, review, deploy: `DEVCORE state "<change folder>" --patch '{"stage": "<the first step picked: test, review, or deploy; done for none>", "append": {"approvals": {"what": "after build: <test, review, deploy, any of them in that order, or none>", "by": "user", "reply": "<the user's reply, word for word>"}}}'`. With an earlier answer (step 1), set only the stage.
4. Go on in the same turn with the first step picked: `dev-test` at stage `test`, `dev-review` at `review`, `dev-deploy` at `deploy`. For none, say the change is done and its code is uncommitted in the working tree.
