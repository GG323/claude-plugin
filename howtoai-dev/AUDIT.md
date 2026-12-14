# howtoai-dev audit

## Checks

`INSTALL.md` and `skill-audit` both run these checks, and each fix is applied only after the user's yes. The columns and kinds are defined in `skill-audit`'s `references/plugin-audit-format.md`.

| ID | Scope | Applies | Kind | Target | Expect | Fix |
| --- | --- | --- | --- | --- | --- | --- |
| D1 | workspace | `json {workspace}/AGENTS/settings.json :: howtoai-dev` | section | `{workspace}/AGENTS.md` | `#Workbooks text` | Add or replace the Workbooks section, before `## Installed skills` (else at the end), with its Contents entry. |
| D2 | workspace | `json {workspace}/AGENTS/settings.json :: howtoai-dev` | import | `{workspace}` | `@AGENTS.md` | Add the line `@AGENTS.md` to the workspace's CLAUDE.md: beside a CLAUDE.md, AGENTS.md does not load without it. |
| D3 | workspace | `json {workspace}/AGENTS/settings.json :: howtoai-dev` | line | `{workspace}/AGENTS.md` | `#Skills line` | Show any old howtoai-dev line and replace it, so `## Installed skills` holds this one line. |
| D20 | workspace | `json {workspace}/AGENTS/settings.json :: howtoai-dev/library` | line | `{workspace}/AGENTS.md` | `#Library rule line` | Add the line as the first entry of `## Rules for agents`; when that section is missing, add it as the first section after `## Contents`, with its Contents entry first. Show any older rule there about `dev-library` and replace it, because the check reports an older wording as missing, not as different. |
| D19 | workspace | `json {workspace}/AGENTS/settings.json :: howtoai-dev` | line | `{workspace}/AGENTS.md` | `#Dev rule line` | Add the line to `## Rules for agents`, right after the `dev-library` line when it is there, else as its first entry; when that section is missing, add it as the first section after `## Contents`, with its Contents entry first. Show any older rule there about starting with `dev-plan` and replace it, because the check reports an older wording as missing, not as different. |
| D21 | workspace | `json {workspace}/AGENTS/settings.json :: howtoai-dev` | line | `{workspace}/AGENTS.md` | `#Workbook rule line` | Add the line to `## Rules for agents`, after the `skill-builder` line when it is there, else after the `dev-plan` line, else as its first entry; when that section is missing, add it as the first section after `## Contents`, with its Contents entry first. Show any older rule there about `dev-workbook` and replace it, because the check reports an older wording as missing, not as different. |
| D4 | workspace | `json {workspace}/AGENTS/settings.json :: howtoai-dev` | json | `{workspace}/AGENTS/settings.json` | `howtoai-dev/workbooks/technologies` | Run INSTALL.md's Workbooks section. |
| D5 | workspace | `json {workspace}/AGENTS/settings.json :: howtoai-dev` | exists | `{workspace}/AGENTS/state/install.md` | a record | Run INSTALL.md's Write and record. |
| D6 | global | always | contains | `{plugin}/agents/goldfish-*.md` | `skills: dev-workbook` | A plugin change through skill-builder: reviewers read workbooks only through that preload. |
| D7 | global | always | absent | `{plugin}/agents/*.md` | `omitClaudeMd: true` | A plugin change through skill-builder: such an agent does not get AGENTS.md. |
| D8 | workspace | `json {workspace}/AGENTS/settings.json :: howtoai-dev && json {workspace}/AGENTS/settings.json :: howtoai/dev_mode` | link | `{plugin}/skills/*` | `{global}/skills` | Run INSTALL.md's Install or link. |
| D9 | workspace | `json {workspace}/AGENTS/settings.json :: howtoai-dev && json {workspace}/AGENTS/settings.json :: howtoai/dev_mode` | link | `{plugin}/agents/goldfish-*.md` | `{global}/agents` | Run INSTALL.md's Install or link. |
| D10 | workspace | `json {workspace}/AGENTS/settings.json :: howtoai-dev && json {workspace}/AGENTS/settings.json :: howtoai/dev_mode` | hook | `{global}/settings.json` | `PreToolUse dev_test_first.py Edit\|Write\|MultiEdit\|NotebookEdit` | Register the hook as INSTALL.md's Install or link says. |
| D11 | workspace | `json {workspace}/AGENTS/settings.json :: howtoai-dev && json {workspace}/AGENTS/settings.json :: howtoai/dev_mode` | hook | `{global}/settings.json` | `PreToolUse dev_safe_target.py ^(Bash\|PowerShell\|Edit\|Write\|MultiEdit\|mcp__.*)$` | Register the hook as INSTALL.md's Install or link says. |
| D18 | workspace | `json {workspace}/AGENTS/settings.json :: howtoai-dev && json {workspace}/AGENTS/settings.json :: howtoai/dev_mode` | hook | `{global}/settings.json` | `UserPromptSubmit dev_reply_log.py *` | Register the hook as INSTALL.md's Install or link says: without it, approvals in the user's name are recorded unverified. |
| D12 | workspace | `json {workspace}/AGENTS/settings.json :: howtoai-dev && json {workspace}/AGENTS/settings.json :: howtoai/dev_mode` | json | `{global}/plugins/installed_plugins.json` | `!plugins/howtoai-dev@howtoai-mods` | Skills and hooks run twice: ask before uninstalling the marketplace copy. |
| D17 | workspace | `json {workspace}/AGENTS/settings.json :: howtoai-dev && not json {workspace}/AGENTS/settings.json :: howtoai/dev_mode` | json | `{global}/plugins/installed_plugins.json` | `plugins/howtoai-dev@howtoai-mods` | Run INSTALL.md's Install or link. |
| D13 | workspace | `json {workspace}/AGENTS/settings.json :: howtoai-dev` | command | `py -3 -I -B "{plugin}/skills/dev-workbook/scripts/workbook.py" audit --workspace "{workspace}"` | no format errors and nothing untagged | Fix through dev-workbook's Propose or Record a version. |
| D14 | workspace | `json {workspace}/AGENTS/settings.json :: howtoai-dev` | command | `py -3 -I -B "{plugin}/skills/dev-core/scripts/devcore.py" settings --workspace "{workspace}"` | configured is true | Run INSTALL.md's Write and record. |
| D15 | global | always | command | `py -3 -I -B "{plugin}/scripts/install_check.py" index` | clean | Update docs/install-index.md through a plugin change. |
| D16 | global | always | command | `py -3 -I -B "{plugin}/scripts/install_check.py" deps` | deps_ok is true, and nothing a chosen option needs is missing | Install what is missing after the user's yes; a deferred step's item is recorded under Left out. |

## Workbooks text

The tool list is filled in from the workspace's dev settings.

```markdown
## Workbooks

Workbooks hold this workspace's rules and facts for {json:AGENTS/settings.json#howtoai-dev/workbooks/technologies}. Before you plan, write, test, review, or judge work on any of them, read the workbook through the `dev-workbook` skill, never by opening its files.
```

## Library rule line

Checked only when the workspace's dev settings list the library (`howtoai-dev.library`).

```markdown
- **Finding information starts with `dev-library`.** For any question about the project's docs or code, invoke `dev-library` first.
```

## Workbook rule line

```markdown
- **Technology rules come from `dev-workbook`.** Read a workbook through it, never by opening its files, as [Workbooks](#workbooks) says.
```

## Dev rule line

```markdown
- **Dev processes start with `dev-plan`.** Every code change, bug fix, or refactor, however small, starts by invoking `dev-plan` before you read or edit code for it; never fix first and plan afterwards. `dev-build` follows, and test, review, or deploy run only when the user picks them.
```

## Skills line

```markdown
- `howtoai-dev` - the dev process (plan, light or full; build the change; then test, review, and deploy only when the user picks them; learn). Settings in `AGENTS/settings.json`, install record in `AGENTS/state/install.md`.
```
