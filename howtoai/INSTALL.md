# Install howtoai

## Contents

- [Before you start](#before-you-start)
- [Check dependencies](#check-dependencies)
- [Ask the install questions](#ask-the-install-questions)
- [Record the choice](#record-the-choice)
- [Install or link](#install-or-link)
  - [Dev mode off](#dev-mode-off)
  - [Dev mode on](#dev-mode-on)
- [Resolve the workspace settings](#resolve-the-workspace-settings)
- [Point the repositories to the workspace](#point-the-repositories-to-the-workspace)
- [Set up the tools' records](#set-up-the-tools-records)
- [Allow the weekly audit](#allow-the-weekly-audit)
- [Offer the general rules](#offer-the-general-rules)
- [Run the audit](#run-the-audit)
- [Summarize](#summarize)

## Before you start

These are instructions for the agent installing the `howtoai` plugin (`skill-builder`, `skill-finder`, `skill-audit`, `skill-design`, `brain-dump`, `grilling`, and `handover`). Follow them top to bottom. They are safe to run again: each step checks what is already set up and changes only what differs.

- **Ask, never assume.** Every install decision is the user's. Word each question for the user's technical level (the `# User settings (command-pane)` block in the system prompt, when there is one), one short message at a time, with your recommendation.
- **Preview, then write.** Every write to `~/.claude/`, to an `AGENTS.md`, or to `AGENTS/settings.json` is shown first (the script's preview without `--write`), and runs only after the user's yes. Never move, delete, or overwrite the user's files; the script refuses to replace a real folder or file, and you do not work around it.
- **The script.** `devmode.py` does every check and write; its contract is [docs/dev-mode.md](docs/dev-mode.md). Call the folder holding this file `<howtoai>`, and run the script as `py -3 -I -B "<howtoai>/scripts/devmode.py" <command>` (`python3 -I -B` outside Windows). Each command prints JSON; read `ok` and `error`.
- **No local copy yet.** If you read this file from the web and have no copy on disk, check Python (`py -3 --version`) and git (`git --version`) by hand now, and run `check-deps` once [Install or link](#install-or-link) has put the files on disk.

Run `status` first (with `--workspace "<path>"` when the user names a workspace). Exit 1 with `needs_setting` means a setting is missing or invalid, as on a first install: tell the user which, and have them make it on or off in [Ask the install questions](#ask-the-install-questions); never assume a value. When it shows a `setting`, this is a rerun: tell the user the current setting (dev mode, workspace, folders, and any `git` problems) and the link counts, and ask whether to keep it or change it. Keeping it still runs every section below, which repairs what is missing.

## Check dependencies

Run `check-deps` and show the user each item that is `missing`, with its `fix`:

- A missing `required` item stops the install until it is fixed; offer to run its fix command, and run it only after the user's yes.
- A missing `optional` item is reported and the install goes on (for example, without `uv` or `chromadb`, `skill-finder` cannot search).
- `file links` is needed only for dev mode; carry it into the dev-mode question.
- `git` is needed for dev mode: dev mode cannot be turned on until it is installed. Carry it into the questions.
- For each `unknown` harness skill, look in your own skill list and report any that is missing; `update-config` and `plugin-authoring` ship with Claude Code.

## Ask the install questions

1. **Dev mode.** Ask: "Do you want to keep the skills, agents, and tools in workspace files, so they are under version control and easier to change?" Explain in one line each: yes keeps the files in the workspace's `AGENTS/` folder (a copy of the plugins, the user's own skills and agents, and the tools' shared settings, all under Git; a team workspace shares a `settings.template.json` and keeps each computer's `settings.json` out of Git) and puts only links in Claude's folders; no is a normal plugin install that updates from the marketplace. Recommend no for someone who will not change the tools, yes for someone who builds or edits them. Say that yes needs the files under Git, which the install checks and offers to set up. If `file links` was missing, say that yes needs Windows Developer Mode for agent links.
2. **Workspace.** The setting is kept in a workspace's `AGENTS/settings.json`, under the `howtoai` key. For yes: which workspace holds the files (an absolute folder path; suggest the current one). For no: which workspace records the setting and gets the conventions block in its `AGENTS.md`. A workspace is required either way, because the setting must be recorded.
   - **Multi-repo workspace:** when the workspace root is not a repository but its direct subfolders are (for example a client folder holding several repositories), the user has set up Git: recommend dev mode on, and say that `AGENTS/` needs a repository of its own and that the other files at the root (such as `AGENTS.md`) stay local. `status` reports this layout as `git.layout` `multi-repo`.
3. **Folders**, for dev mode on only. Recommend the defaults: the source folder `AGENTS` (the user's own skills in `AGENTS/skills/`, agents in `AGENTS/agents/`, docs in `AGENTS/docs/`) and the plugins folder `AGENTS/plugins` (a clone of the plugins). A harness folder (`.claude`, `.agents`, `.copilot`) is never the source folder: those folders, global and in the workspace, hold only links.
   - **Main development workspace:** the workspace whose `AGENTS/plugins` holds the clone is the main one, and the global links point to it. Recommend making the workspace being installed the main one with its own clone. When the user wants to keep another workspace as the main one, pass that workspace's clone (the folder above the pointer's `howtoai_root`) as an absolute `--plugins-folder`: nothing is cloned or linked again, and the pointer stays there.
   - **Clone source:** the public repository `https://github.com/GG323/claude-plugin`, or a local development clone the user names (for example, the folder where they build the plugins), cloned with `git clone "<local path>"` so its committed history comes along. Only committed changes are cloned: when that folder has uncommitted changes, say so and ask whether the user commits them first.
   - Moving existing files into a new layout is a separate decision; do not offer to do it here.

## Record the choice

If the workspace has no `AGENTS.md`, say so and offer `skill-audit`'s workspace audit to draft one; the plugin audit ([Run the audit](#run-the-audit), checks H9 and H11) then adds the `howtoai` lines. The setting itself does not need it.

Run `set` with the answer and without `--write`, for example `set --dev-mode on --workspace "<workspace>"` (add `--source-folder` or `--plugins-folder` only for a folder that is not the default). Show the user its `diff` (the `howtoai` key in `AGENTS/settings.json`; other tools' keys stay as they are), the `previous` setting when there is one, and the `pointer` it writes to `~/.claude/howtoai/install.json` (which workspace holds the setting, and where the plugin is). After their yes, run it again with `--write`.

When the files are not on disk yet (dev mode on with no `howtoai/` in the plugins folder), run `set --write` now and again after the clone, from the clone's own `devmode.py`, so the pointer's `howtoai_root` points at the clone.

Show the user each of the `problems` in `git`, and fix one only after their yes; with dev mode off (`git.required` false) they are advice only. Show its `notes` too; they need no fix.

- **`AGENTS/` has no Git** (`git.agents_git.repo` is `null`: neither `AGENTS/` nor the workspace folder is a repository, or the workspace repository ignores `AGENTS/`): ask once, offering the choices in `git.agents_git.fixes`: `agents`, set up Git in `git.agents_git.folder` (recommended), or `workspace`, put the whole workspace folder under Git instead. `workspace` is there only when the workspace folder is not a repository and none of its subfolders is, so it never nests the user's repositories in a new one. Run `git init` in the folder the user picks, and write a `.gitignore` in it with `state/` (run records and caches; `AGENTS/state/` in a workspace repository), and the plugins folder only when it is a git clone of its own; a plain copy the user keeps in `AGENTS/` is tracked like the rest. Write the `.gitignore` with the file tools after showing it. When the workspace repository ignores `AGENTS/`, the other way is to remove `AGENTS/` from that `.gitignore`; offer it next to `agents`. When `git.agents_git.repo` is set, ask nothing about it.
- Never add, commit, create a remote, or push: the first commit can hold private files, so it is the user's.
- **Ignored:** show which folder, and ask whether to change that `.gitignore` or leave it.
- **`settings.json` must not be shared** (the workspace has a `settings.template.json`): offer to add `settings.json` to that repository's `.gitignore` (written with the file tools after showing it) and, when Git still tracks it, `git rm --cached` on it, which keeps the file on this computer; another clone that pulls that change loses its copy and rebuilds it with [Resolve the workspace settings](#resolve-the-workspace-settings). Run each only after the user's yes.
- **Anything else:** show the message and list it under Missing in [Summarize](#summarize).

Dev mode needs working Git. With dev mode on, go on to linking only when Git is installed and `git.problems` is empty; if the user declines a fix, offer dev mode off and run `set` again.

## Install or link

Take the route for the user's dev-mode answer.

### Dev mode off

1. Run `claude plugin list` (or `/plugin` in a session). If `howtoai@howtoai-mods` is installed, say so and skip to step 3.
2. Show the user the install commands and run them after their yes: `claude plugin marketplace add GG323/claude-plugin`, then `claude plugin install howtoai@howtoai-mods` (in a session: `/plugin marketplace add GG323/claude-plugin` and `/plugin install howtoai@howtoai-mods`; in the desktop app: **+** next to the prompt box, **Plugins**). Tell the user to run `/reload-plugins` or start a new session afterwards.
3. Run `status`. A `link-ok` entry whose name is one of the seven `howtoai` skills is left from dev mode and makes each skill show twice. List them, and after the user's yes remove each with `unlink --dest "<path>" --write`, which removes only the link.

Skip the Dev mode on section.

### Dev mode on

1. **Get the source.** Run `status` and read `paths.plugins`. If `<paths.plugins>/howtoai/` exists, use it; with `paths.plugins_shared` true it is another workspace's clone, already linked from there, so step 2 normally finds every plugin link as `none`. Otherwise, if the plugins folder is missing or empty, show the user `git clone <clone source> "<paths.plugins>"` (the source from [Ask the install questions](#ask-the-install-questions), item 3) and run it after their yes, then run `set --write` again from the clone (see [Record the choice](#record-the-choice)) and run `check-deps` from it. If the folder exists with other files, stop and ask the user where the clone should go.
2. **Plan the links.** Run each `link` below without `--write`, and show the user one list: what will be created, what already links there (`none`), what links elsewhere (`replace`), and what is refused.
   - **Plugin skills, global:** each folder in `<paths.plugins>/howtoai/skills/`, with `link --source "<path>"`, plus `--harness agents` or `--harness copilot` for `~/.agents` or `~/.copilot` when those folders exist.
   - **The workspace's own skills and agents:** each skill folder in `paths.skills` and each agent file in `paths.agents`, linked into this workspace only, with `link --source "<path>" --into workspace --workspace "<workspace>"` (and `--harness agents` or `copilot` when the workspace has those folders). Link one globally as well only when the user wants it in every workspace.
   - A source inside a harness folder is refused: harness folders hold only links. Offer to move such a skill into `AGENTS/skills/` first, after the user's yes.
3. **Refusals.** A real folder or file in the way is never replaced: name it, and say the user can move it aside (for example, into the source folder or a backup folder) and rerun this step. A link to somewhere else is replaced only when the user says so, with `--replace-link`; when this workspace becomes the main development workspace, its links replace the ones that point to the old main workspace's clone.
4. **Create.** After the user's yes, run each planned `link` with `--write`. A Developer Mode error stops the agent links only: report it with its fix and go on.
5. **Duplicates.** A marketplace copy beside the links is found and fixed in [Run the audit](#run-the-audit).

## Resolve the workspace settings

Only when the workspace has `AGENTS/settings.template.json`, the team's shared settings ([The shared template](docs/dev-mode.md#the-shared-template)); otherwise skip this section. This computer's `AGENTS/settings.json` is built from it, so the other plugins' installs and the tools find their settings.

1. Run `settings --workspace "<workspace>"` without `--write`. Tell the user the folders it found, each with how (`remote`, `default`, `saved`) and a warning for each that does not exist (`exists` false).
2. For each name in `missing`, ask the user where that folder is on this computer, relative to the workspace, giving its `about`, and its `default` as the recommendation (or the folder whose remote matched, when you see one). A folder the user does not have yet, such as a repository they have not cloned, can still be given by the name it will have. A folder marked `may_be_missing` belongs to an optional tool (for example the backups folder of local deploys, which a user who never deploys on their own computer does not need): say so, and the user can keep the default even when it does not exist. Ask all of them in one round.
3. Run it again with one `--local NAME=FOLDER` per answer, still without `--write`, until `complete` is true. Show the `diff`, and name the `replaced_keys`: the template's values replace those keys in the file, so a value the user changed only in their own `settings.json` is lost; when they want to keep it, the change belongs in the template, made and shared by them first. The `howtoai` key and the `kept_keys` stay as they are.
4. After the user's yes, run it with the same `--local` options and `--write`.

On a rerun the saved answers are used, so only a folder the template added since is asked.

## Point the repositories to the workspace

Only when the workspace's `AGENTS/settings.json` lists its repositories in `workspace.repositories` (a multi-repo workspace whose team keeps the list in the template); otherwise skip this section. Each repository then gets an `AGENTS.md` whose first line under the title points to the workspace's `AGENTS.md`, so a session started inside one repository, with any agent tool, is told where the higher-level and project instructions are. An existing `CLAUDE.md` gets the same line, because Claude Code reads no `AGENTS.md` beside one. A file Git does not track is added to the repository's `.gitignore`, so the list is visible; that `.gitignore` change shows in `git status`. A tracked `AGENTS.md` or `CLAUDE.md` gets the line the same way; nothing is committed.

1. Run `child-agents --workspace "<workspace>"` without `--write`. Show the user each repository's files with their `action` and `diff`, and name each repository that is `missing` or `not a repository`, which is skipped.
2. A file with a `note` is one Git tracks, such as a team's `CLAUDE.md`: say that its change shows in `git status` and that committing it is the user's choice.
3. After the user's yes, run it again with `--write`.

## Set up the tools' records

The tools keep their records (registries, lessons, logs) in `AGENTS/state/<tool>/` of the workspace the pointer names, never in their own folders, so the plugin stays safe to publish; `skill-audit`'s `references/storage-conventions.md` says where everything goes. Run `status` and read `paths.state`.

1. **Records from an older layout.** Look for a `state/` folder in a skill of the `howtoai` folder (`<howtoai root>/skills/*/state/`) and, with dev mode off, of each installed copy of the plugin under `~/.claude/plugins/`. Each file goes to `<paths.state>/<skill>/` under the same name: `skill-builder`'s `registry.md` and `lessons.md`, `skill-audit`'s `exceptions.md`, `exclusions.md`, and `run-log.md`, and `skill-design`'s `design-log.md`.
2. **First install.** When `<paths.state>/skill-builder/registry.md` or `lessons.md` is missing after step 1, copy it from `<howtoai root>/skills/skill-builder/assets/` (an empty registry and lessons file), because `skill-builder` stops when its records are missing. `skill-audit` and `skill-design` create their records on first use.
3. Show the user one list of the moves and new files, and after their yes make them with the file tools. Never move over a file that already exists: list it and ask which to keep. Remove each `state/` folder emptied by a move; one left behind is reported by `skill-audit`'s check K1.

## Allow the weekly audit

Only when the user has, or wants, the weekly `skill-audit` scheduled task: nobody is present in that run, so without an allow rule in `~/.claude/settings.json` it stalls on a permission prompt. Otherwise skip this section.

1. Read `permissions.allow` in `~/.claude/settings.json`. The rule is `Skill(skill-audit)` with dev mode on and `Skill(howtoai:skill-audit)` with dev mode off, because a plugin's skills carry the plugin's name. When it is there, go on.
2. Show the user the exact edit, with the file's path and the line:
   - **`Skill(environment-audit)` is there** (the skill's former name): replace it with the rule.
   - **An allow list without either:** add the rule as one more entry.
   - **No file, or no allow list:** merge in `{"permissions": {"allow": ["<rule>"]}}`, keeping everything else.
3. The user makes the edit, because permission rules are theirs: never write it yourself or through another skill. When they say it is done, read the file again and confirm that it is valid JSON with the rule in it. When they leave it, put it under Missing in [Summarize](#summarize).

## Offer the general rules

The workspace's `AGENTS.md` keeps its rules for agents in `## Rules for agents`, the first section after `## Contents`: first the plugins' key-skill lines, which [Run the audit](#run-the-audit) and the `howtoai-dev` install add, then general rules the team owns. Skip this section when the workspace has no `AGENTS.md`.

1. Compare that section with the rules below. A rule counts as there when the section already says the same thing in any wording; never replace or reword one.
2. Offer the missing ones once, in one preview, filled in: `<findings log>` is the workspace's `workspace.findings_log` setting, written relative to the workspace; when that setting is empty, write `is reported to the user as you go, never with a secret or personal data.` in place of `goes into [<findings log>](<findings log>) as you go, never with a secret or personal data, and you tell the user about it.` Say that the team can add its own details later, such as the pages its production changes follow, and that no audit checks this wording.
3. After the user's yes, add them at the end of the section with the file tools; when the section is missing, add it as the first section after `## Contents`, with its Contents entry first. A no stands for this run: list it under Missing in [Summarize](#summarize).

```markdown
- **Never touch production.** Do not run commands, queries, or deployments against production databases, clusters, or storage; production changes are done by the team, following its own procedures.
- **No secrets in files or chat.** Do not copy passwords, connection strings, keys, or tokens into new files, commits, or messages.
- **Branches and PRs.** Work on a feature branch from the repository's default branch, and never push to the default branch directly.
- **One repository per change** unless the task needs more; each repository has its own Git history.
- **Log security findings.** Every vulnerability or security finding you come across, even one unrelated to your task, goes into [<findings log>](<findings log>) as you go, never with a secret or personal data, and you tell the user about it. Fixing it stays a separate change unless the user asks.
```

## Run the audit

[AUDIT.md](AUDIT.md) holds everything this install must leave true, so it is checked the same way here and in every later audit.

1. Run `py -3 -I -B "<howtoai root>/skills/skill-audit/scripts/check_plugins.py" --audit "<howtoai root>/AUDIT.md" --workspace "<workspace>"`.
2. For each `fail`, show the check's fix and any `text` as a preview, and apply it after the user's yes. For each `needs-approval`, show the command, run it after the user's yes, and judge it by its `pass_when`. Judge a `review` from its listed files. An `invalid` is a broken check: report it, never count it as passed.
3. Run it again until the only failures are the ones the user declined. Those go under Missing in [Summarize](#summarize).

## Summarize

End with one short chat message in this shape, with "none" for an empty line:

```text
howtoai install
- Git: working (or: <problems>)
- Dev mode: on, source folder `<source>`, plugins `<plugins>` (or: off, marketplace install)
- Links: <n> created, <n> already fine, <n> refused (<names>)
- AGENTS.md and AGENTS/settings.json: <what changed in which workspace; with a template, the local folders set>
- Repositories: <n> AGENTS.md created, <n> pointer lines added, <n> already fine, <n> skipped (or: no repositories listed)
- Records: <n> moved to AGENTS/state, <n> created (or: already in place)
- Settings: allow rule for the weekly audit in place (or: not needed; or: waits for the user's edit)
- Missing: <dependencies or steps still open, with their fix>
```

When something stays open, end with the one step the user should take next.
