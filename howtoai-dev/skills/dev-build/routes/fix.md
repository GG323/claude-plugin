# Route: fix

Done: every fix-now finding of the latest review is applied as the smallest full fix, each hunk traced to its finding ID, the gate passes, and the build is recorded with the stage at `test` when the after-build choice includes test (or the change has none), else at `review`, so the tests, when picked, and then `dev-review` run again. Entered from [SKILL.md](../SKILL.md#routes) at stage `human-review`.

## Start the fix

1. Take the review file with the highest round. The findings to fix are the rows whose Your choice is `fix now`; `later` findings become work items through `dev-plan`, and `decline` findings are already recorded by `dev-review`. Their finding IDs (`R<round>-<letter><n>`, for example `R1-C2`) are the only IDs a hunk can trace to.
2. `<n>` is one more than the highest `n` in `builds`. Tell the user: "Applying <count> fix-now findings from review round <round> (build <n>)".
3. `DEVCORE state "<change folder>" --patch '{"stage": "build"}'`.

## Fix and trace

1. Consult the workbook for the files the findings name, as in [Consult the workbook](build.md#consult-the-workbook); when `build.gate` is empty, [Set the gate](build.md#set-the-gate) next.
2. `BUILD start "<change folder>" --n <n> --wi <the work item the findings belong to, or whole> --route fix --review review-<round>.md`, then the baseline as in [Snapshot and baseline](build.md#snapshot-and-baseline).
3. Apply each finding's proposed fix, or a smaller one that fully fixes it, with [the ladder](../SKILL.md#the-ladder), [Find the callers](build.md#find-the-callers), and [Climb the ladder and edit](build.md#climb-the-ladder-and-edit). A fix-now mark covers a change to a test only when the finding's proposed fix names that test file: record that approval with its `"paths"` and `"by": "fix-now choice"`, never `"by": "user"`. Any other change to a test, to CI, or to a lockfile stops and asks, as in the Build route.
4. A fix that adds a test, or replaces a test that takes over a test-map row, writes that test first the way `dev-test`'s Write route writes one row (its map row, the test, the red check), without that route's start check and without moving the stage. Before the fix goes on, the new test must fail for its Expected red reason where the behaviour it pins is absent: on the code as it is now for a finding's fix, or on the change's base commit for a row the change itself makes pass.
5. Trace every hunk to its finding ID, as in [Trace every hunk](build.md#trace-every-hunk).

## Gate and record

1. Run the gate with `--label after` and fix within `build.max_fix_rounds`, as in [Run the gate](build.md#run-the-gate), except the tests: when the user picked test, `dev-test`'s Run route runs them at stage `test`, after this route.
2. Write `build-<n>.md` with Route `fix` and the file tools, run `BUILD check`, and record the build with `"route": "fix"`, as in [Record and hand on](build.md#record-and-hand-on); then `DEVCORE state "<change folder>" --patch '{"stage": "<test or review>"}'`: `test` when the latest `after build:` approval names test or there is none, else `review`.
3. Close with the short report: the findings fixed, any you could not fix and why, the gate, and the Skipped or unchecked lines.
