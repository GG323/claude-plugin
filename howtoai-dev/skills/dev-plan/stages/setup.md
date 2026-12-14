# Stage: setup

## Settings

Goal: the workspace and its merged dev settings (`plan_folder`, `tracker`, `review`, `workbooks.technologies`).

1. `DEVCORE root --cwd "<the session's working directory>"`. With no workspace found, ask the user which folder it is and pass `--workspace` from then on.
2. `DEVCORE settings --workspace "<workspace>"`. When `configured` is false, run `dev-core`'s Setup route now (that section of its `SKILL.md`), then read the settings again.

## Change folder

Goal: one change folder, new or resumed.

1. Read `<workspace>/<plan_folder>/INDEX.md` when it exists. When the user named a change, or one at stage `plan` or `accept` matches the request, ask in one line whether to continue it. If yes, read `DEVCORE state "<folder>"` and its files, and resume at the first stage whose output is missing, then skip the rest of this stage except [Recall](#recall):

   | Missing | Resume at |
   | --- | --- |
   | `path` or `size` in state | [scope](scope.md) |
   | answers in `questions.md` for open crucial items | [grill](grill.md) |
   | `{placeholder}` text in `plan.md` | [draft](draft.md) |
   | full path: no `plan-review-<n>.md`, or the stop rule not met | [review](review.md) |
   | full path: a needed split with an empty `wi/` | [split](split.md) |
   | no plan approval in state | [accept](accept.md) |

2. Otherwise `DEVCORE new-change --workspace "<workspace>" --title "<short plain title from the request>"`, and say "Started change `<change-id>`."
3. Copy `dev-core`'s `plan.md` and `questions.md` templates (`../dev-core/assets/templates/`) into the folder with the file tools (see `dev-core`'s [Plan folder contract](../../dev-core/SKILL.md#plan-folder-contract)), filling only `{title}` and `{change_id}`. Add no sections: the templates are exempt from the title and contents rules.

## Ticket

Goal: the request's agreed behaviour, from its ticket, before anyone explores.

1. When the request names a ticket (a tracker key, a link, or a pasted ticket), read its title, description, and every comment: through the tracker's connector or CLI (`tracker` in the settings), read-only, or from the pasted text. Without access, ask the user once to paste them, and go on with what the request says.
2. Write `<change folder>/ticket.md`: the title, the description, and the comments in order with author and date, as read. Leave out secrets and personal data other than names.
3. From the comments, note each agreed behaviour, decision, rejected option, reproduction step, and named file or table. Scope turns each into a `ticket` row; a comment that answers a grill item settles it with the comment as its source.

## Recall

- Read `<workspace>/AGENTS/state/lessons.md` when it exists; keep the lessons that match the request, its areas, or its technologies, and cite them by ID where they shape a decision.
- From `INDEX.md`, check the open changes (not `done` or `dropped`) that may touch the same area. An overlap is a scope fact, for example "change `2026-11-12-session-cache` also edits `src/auth/`".
