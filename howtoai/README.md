# claude-plugin

## Contents

- [Plugins](#plugins)
- [Install](#install)
- [Update](#update)
- [Skills and agents](#skills-and-agents)

## Plugins

This repository is the `howtoai-mods` plugin marketplace for Claude Code. It holds these plugins:

- [howtoai](howtoai/) - seven skills:
  - `howtoai:skill-builder` - creates, changes, or repairs a skill, a tool (subagent, hook, mod, plugin, slash command), or an automated or scheduled procedure, after asking about the crucial details and showing the plan as a page.
  - `howtoai:skill-finder` - finds existing skills, plugins, and tools across the approved marketplaces, and vets a candidate before install.
  - `howtoai:skill-audit` - audits the Claude environment and its workspaces and publishes one HTML report.
  - `howtoai:skill-design` - builds and reviews HTML pages in the HowToAI house design or a client's, with the design studio, a local web app that keeps the house and client designs and the default design in `AGENTS/state/skill-design/designs.db` of the main workspace.
  - `howtoai:brain-dump` - sorts a brain dump into the right project and section of the workspace's plan doc (usually `TODO.md`), after a placement preview.
  - `howtoai:grilling` - the shared method for asking the user the decisions a task needs, in short rounds of numbered questions with recommended answers; used by `skill-builder` and the `howtoai-dev` skills.
  - `howtoai:handover` - hands the work over to a new session; text after the command says what context to send and what to leave out (`/howtoai:handover only the API work, leave out client names`).

No skill keeps state in its own folder: what a skill writes for itself goes in `AGENTS/state/<skill>/` of the main development workspace, as `skill-audit`'s storage conventions say, so it stays on the machine that made it and never reaches this repository.

[Claude Code mod programming](docs/mod-programming.md) is the developer reference for the mods: workflow, the API used so far, and what has been tested.

## Install

At the prompt of a Claude Code terminal session (repeat with `howtoai`):

```text
/plugin install command-pane --marketplace GG323/claude-plugin
```

From a shell:

```bash
claude plugin install howtoai@howtoai-mods
```

In the desktop app's Code tab: click **+** next to the prompt box, then **Plugins**, add the marketplace `GG323/claude-plugin`, then add `howtoai` and `howtoai-dev` at user scope.

## Update

Installed plugins run the copy made at install time. After pushing a change, raise `version` in that plugin's `plugin.json`, then run `claude plugin update <plugin>@howtoai-mods` and `/reload-plugins`.

## Skills and agents

None apply.
