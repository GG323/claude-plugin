# Route: write

Done: a test map with one row per criterion and the tests written in the repository. **Tests first** (stage `tests-first`): written before any product code, with a red check that proves each new test fails for its expected reason, after which the stage is `build`. **After the build** (stage `test`, the user picked test and no tests were written first): written against the built code, then run through the [Run](run.md) route.

## Check the start

1. `DEVCORE state "<change folder>"` must show an approval with `"what": "plan"` and, unless the route (state key `path`) is `light`, `loops.plan-review` of 1 or more, with that `plan-review-<n>.md` in the change folder; and either stage `tests-first` (**tests first**), or stage `test` with no test map and a latest `after build:` approval that names test (**after the build**). Otherwise stop: a plan at `plan` or `accept`, or a full-path plan approved without a review round, goes back to `dev-plan` (its [review](../../dev-plan/stages/review.md) stage for a missing round), and a change at `test` that already has a test map takes the [Run](run.md) route.
2. The unit of work: the work item the user names, else the first item in `wi` whose `depends_on` items already have a green run in `test_runs`, else the whole plan when there is no split. Say which in one line.

## Read the inputs

1. From `plan.md`: the Verification section (criteria, end-to-end path, side effects, behaviour that must not change, cannot be verified here), the scope facts marked `test` or `untested`, and the Design details. From `wi/<n>.md`: its acceptance criteria and end-to-end check.
2. `WORKBOOK resolve --workspace "<workspace>" --stage tests-first --paths <the files the plan names, with their project files> --markdown`, and record the receipt as `WORKBOOK` returned it: `DEVCORE state "<change folder>" --patch '{"append": {"receipts": <receipt>}}'`. A technology in `missing` pauses only the tests that need it while `dev-workbook` runs its Create with the user.
3. **Library**, when the change folder has `library-picked.md`: read it and `library-resolve.json`'s `tested by` entries. An existing test of the touched code or of a picked caller is where new tests go (extend it in its own style); a picked caller or data reader the fix could break gets a "must not change" row. When the unit of work touches files the plan's Resolve did not cover, run `dev-library`'s Resolve on them with `--out "<change folder>/library-resolve-test.json"` and pick from it the same way.
4. New tests follow the existing tests next to the touched code (framework, layout, naming, fixtures, how they reach services); a pattern the workbook names as MUST wins over the local habit, and you say so.

## Map criteria to tests

1. Copy `dev-core`'s [test-map template](../../dev-core/assets/templates/test-map.md) to `<change folder>/test-map.md` (or `test-map-<n>.md` for a work item) with the file tools (see `dev-core`'s [Plan folder contract](../../dev-core/SKILL.md#plan-folder-contract)), and fill one row per criterion:
   - **Level:** unit, integration (database, queue, HTTP pipeline, file system), or end-to-end for the plan's end-to-end path, driven the way the plan says and written as a script file next to the tests, so the path is repeatable and its Test column names that file; when no script can fail before the code exists, the Expected red reason says why. `manual` or `not verifiable here` only when the plan's Verification section says so, with its reason.
   - **Expected red reason:** the failure that proves the test reaches the missing behaviour, for example "returns 200 instead of 429". After the build, write what it would have failed on before the change, put `after the build: no red check` in its Red result, and set the map's Red check to `not run: written after the build`.
   - Each "Behaviour that must not change" entry is a criterion, numbered after the plan's criteria; its test must pass now and after the build.
   - A plan assumption a test can pin may get a row sourced `plan.md Assumptions` (optional).
2. A Characterization tests row for each untested neighbour in the scope facts. It pins today's observable behaviour with real inputs and outputs, and must pass before the build.
3. List each workbook statement that shaped a test under Workbook statements applied, by ID.
4. Resolve again with the new test files' paths added, record its receipt as in step 2 of [Read the inputs](#read-the-inputs), and add the statements that shaped a test. A test file in a technology in `missing` pauses as code does. Write an end-to-end script only in a language or tool that has a workbook; otherwise drive the path from the project's own test framework.

## Write the tests

1. Only test files, test data, test settings files (for example `appsettings.Test.json`, `.env.test` with test-only values), and the change folder change. Tests first: prefer tests that compile against today's code and fail by assertion; a test that needs a missing type or member still references it, and never add the type yourself.
2. Write the characterization and "must not change" tests first.
3. Data is synthetic only. Isolation is a rolled-back transaction per test, or a database or schema per run. Side effects go to a catcher or the provider's test mode, set in the test settings.
4. A test that would need a real external service with no test mode or catcher gets `not verifiable here` with the reason, and you tell the user.

## Red check

Tests first only. After the build, skip to [After the build](#after-the-build).

1. Run the tests through the [Run](run.md) route with the route name `red-check`: targets classified once, then the entry points in two passes with the framework's filter, into one `test-run-<n>.md`:
   - **Pass A:** the characterization and "must not change" tests, while the project still compiles. Skip it when there are none.
   - **Pass B:** the new tests.
2. Fill each Red result against the map:
   - **Failed as expected:** matches the expected red reason. A compile error naming the missing type or member counts for every new test in that test project.
   - **Passed early:** strengthen the test, or ask the user whether the criterion is already met; record the answer in Open points.
   - **Failed for another reason** (a fixture path, a missing package): the test is broken, not red. Fix it and rerun.
   - A failing characterization test is a wrong pin: fix it to match today's behaviour.
3. The map's Red check is `passed` when every testable criterion failed as expected and every characterization test passed; otherwise `failed`, and stop with the open points as questions.
4. On `passed`: `DEVCORE state "<change folder>" --patch '{"stage": "build"}'` (Run already recorded the run), say so in one line, and go on with `dev-build` in the same turn unless the user said to stop after the tests or a blocking question is open. Never ask whether to.

## After the build

Only for tests written after the build; there is no red check, because the code they test already exists.

1. Check that every Red result says `after the build: no red check`, and that the map's Red check says `not run: written after the build`.
2. Run the tests through the [Run](run.md) route at stage `test`, route name `run`. It records the run, regenerates `TESTING.md`, and moves the stage on: a green run to the next step the user picked after the build, a red one back to `build`.
