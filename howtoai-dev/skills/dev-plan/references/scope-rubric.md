# Scope rubric

## Risk factors

The riskiest factor sets the size, not the count of files.

| Factor | Small | Medium | Large |
| --- | --- | --- | --- |
| Components touched | one, in line with its existing code | one subsystem, with new parts inside it | a new system or subsystem, or several subsystems |
| Data | none, or reversible (a new nullable column, a new table) | a migration that can be rolled back | a change to existing data that cannot be undone (drop, rename, rewrite, backfill without a copy) |
| Contracts | none | a new endpoint, message, or setting others may start to use | a change to an existing public API, message, file format, or schema others read |
| Outside effects | none | new calls to a service already in use | new sends, payments, or external services; anything a user outside the team sees at once |
| Repositories | one | one | more than one |
| Reversibility | a revert undoes it | a revert plus a known step (a down migration, a flag) | a revert alone does not undo it |
| Untested neighbours | covered, or untested with at most three callers (`dev-test` pins them with characterization tests when tests are written) | more than three callers, some untested | no tests on the touched path, and many callers |
| Precedent | the codebase does the same elsewhere | a new pattern a workbook covers | a technology with no workbook and no precedent |

Cite the facts that set a factor next to the size reason, for example "Large: renames `users.email` (`db/migrations/012.sql:4`), read by the billing service (inferred: shared schema in `docs/architecture.md`)".

## Sizes

- **Small:** a bug fix or a change in line with the codebase, reversible.
- **Medium:** a new feature in one subsystem that fits one build session.
- **Large:** a new system or subsystem, an irreversible data or contract change, or a change across repositories.

What each size means for the plan, the review, and the split is in the `draft`, `review`, and `split` stages.

- Anything irreversible is at least Medium; an irreversible data or contract change is Large.
- Size the change as requested, before the plan's mitigations: an expand-then-contract order makes a rename safe to ship, but the change is still sized by the rename.
- When two sizes fit, pick the larger and say why.

## In scope or out

A change covers the whole problem it was asked for. Decide each item the request, the ticket, or the facts bring up with this rule, and list every item left out under the plan's Out of scope, with its reason.

- **A bug: the whole bug is in.** The symptom everywhere it shows, its root cause (also when it sits in another component of the same repository), the data it already broke (a repair, sized by the [risk factors](#risk-factors)), every path with the same defect, and the tests and docs the fix needs.
- **A feature: the whole feature is in.** Everything a user needs for it to work end to end: its screens, endpoints, data, settings, permissions, error handling, tests, and docs.
- **Out:** only a different problem or feature (another symptom with another cause), an improvement nobody asked for (speed, a redesign, a clean-up), or work another ticket or team already owns. A defect found nearby that is neither this bug nor its cause is out, as a follow-up.
- **Too broad or unrelated:** when the request is unrelated to the ticket it names, or so general that it is a project rather than a change ("create a whole app or module"), do not plan it as one change. Say so, and ask the user to narrow it or to turn it into several changes, recommending which one to plan first.
- **Unsure:** when an item is neither clearly in nor clearly out, ask it as a [grill item](grill-items.md), recommending "in" when it is part of the same bug or feature. Never move part of the same bug or feature into a follow-up or another work item without the user's yes.

A change that grows during planning, for example when its root cause or broken data is found later, stays one change: size it again with the risk factors and tell the user the new size.

## One session

A unit of work fits one agent build session when all of these hold:

- about 25 files or fewer, in one repository and at most two components;
- its tests can be written and run in the same session, against local or test targets;
- no decision that another unbuilt item makes.

A Medium change is split only when it clearly breaks one of these, and one bug's fix is never split unless the user asks. A work item that breaks one is split further or merged with the item it depends on.
