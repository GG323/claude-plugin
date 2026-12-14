# Storage conventions

Where a tool's settings, shared files, and records live, so tool files stay safe to publish and a team shares only what helps it. `skill-builder` places every setting, shared file, and record of a tool it builds by this file; [checks K1 to K5](checks.md#storage-checks) audit it.

## The three places

| Place | What goes there | Git |
| --- | --- | --- |
| `AGENTS/settings.json` | **Settings**: what the user may review or change between runs (preferences, defaults, allow and deny lists, environment names, schedules, thresholds), and the folders of this computer. One top-level key per tool, named for the tool; a tool reads and writes only its own key and keeps every other key as it is. | Left out when the workspace shares a template |
| `AGENTS/<topic>/` | **Shared files**: files the team gains from (scripts, rules, knowledge, logs people read), in a folder named for the topic, not the tool, for example `deploy/`, `library/`, `workbooks/`. | Tracked |
| `AGENTS/state/<tool>/` | **Records**: what a tool writes for itself and the team gains nothing from (registries, run logs, accepted exceptions, caches, markers, approvals, install records). | Left out |

- **Shared settings.** In a workspace shared with a team, the values everyone shares are in `AGENTS/settings.template.json`, tracked. Each folder that differs per computer is a `<local:NAME>` placeholder with a `$local` entry (`about`, `default`, and `remote` for a repository); a folder only an optional tool needs, such as the backups of local deploys, also gets `may_be_missing: true`. The `howtoai` install's *Resolve the workspace settings* step builds each computer's `settings.json` from it. A shared value changes in the template, never only in `settings.json`, because the next build replaces it.
- **Which workspace.** A tool used in one workspace keeps its settings, shared files, and records in that workspace's `AGENTS/`. A tool used in every workspace keeps them in the main development workspace, the `workspace` that `~/.claude/howtoai/install.json` names (`devmode.py status` prints its folders, `paths.state` among them). Per-user defaults that hold across workspaces go in `~/.claude/<tool>/`.
- **Working files** that one person reads, such as `plans/` (change plans, reviews, and roadmaps), sit in a topic folder like shared files but stay on that computer: Git leaves the folder out, so the shared-file rules do not apply to it.
- **Personal data** a tool needs goes in `settings.json`, under the tool's key, or in its records, kept minimal and with a prune rule; never in shared files.
- **Not in any of them:** secrets. A tool gets a secret at run time from an environment variable, a signed-in CLI (`az`, `gh`), a connector, or a prompt, never from a file it reads or writes.

## Choose the place

Ask in this order; the first yes decides.

1. Does it differ per computer (a folder, a path, a machine name)? A `<local:NAME>` placeholder in the template, resolved into `settings.json`.
2. Would the user review or change it between runs? `settings.json`, under the tool's key.
3. Would someone else on the team use it? `AGENTS/<topic>/`, with no personal data and no path of one computer.
4. Otherwise it is a record: `AGENTS/state/<tool>/`.

## Tool, hook, and plugin folders are stateless

A skill, agent, command, hook, or plugin folder holds only what ships with it: instructions, `references/`, `assets/`, `examples/`, `scripts/`, and `evals/`. Every file in it must be safe to publish:

- no `state/` folder and no file a run writes, because a plugin install may be read-only, and a run would mix one user's records into the tool;
- no path of one computer (a drive-letter path, a user's home folder, a workspace's own folder names) and no personal data; the tool reads such values from settings, and test inputs under `evals/` use made-up ones;
- no secret, as above.

Files the tool's maintainer generates from public sources and ships with it, such as `skill-finder`'s search index, are part of the tool, not records.

The exception is a place the user chooses: a folder the user gives in settings, or a file the user names in a request. The tool then reads or writes there, but never stores the user's choice in its own folder.

## Git

`AGENTS/` is under Git, which leaves out `state/`, any folder of working files such as `plans/`, and `settings.json` when `settings.template.json` exists, usually through `AGENTS/.gitignore`.
