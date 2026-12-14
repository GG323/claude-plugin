# HowToAI plugins for Claude Code

Build, check, and keep your own AI tools, and give your coding agent a development process with reviews and safety rails.

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE) ![howtoai 1.0.0](https://img.shields.io/badge/howtoai-1.0.0-informational) ![howtoai--dev 1.0.0](https://img.shields.io/badge/howtoai--dev-1.0.0-informational) ![Claude Code plugin](https://img.shields.io/badge/Claude%20Code-plugin-orange)

> [!IMPORTANT]
> Plugins run with your permissions. Read what you install. These plugins send nothing anywhere on their own: they work in your files, preview each change to your settings and folders before writing it, and the `howtoai-dev` hooks block commands aimed at production. See [Safety](#safety).

## Contents

- [Quick start](#quick-start)
- [Choose your setup](#choose-your-setup)
- [What is in howtoai](#what-is-in-howtoai)
- [What is in howtoai-dev](#what-is-in-howtoai-dev)
- [Also in this repository](#also-in-this-repository)
- [Requirements](#requirements)
- [Safety](#safety)
- [Update and uninstall](#update-and-uninstall)
- [Repository layout](#repository-layout)
- [Versions](#versions)
- [Contributing](#contributing)
- [License](#license)

## Quick start

In a Claude Code session:

```text
/plugin marketplace add GG323/claude-plugin
/plugin install howtoai@howtoai-mods
/reload-plugins
```

Then try your first prompt:

```text
Build me a skill that turns my meeting notes into a follow-up email.
```

`skill-builder` asks a few questions, shows you the plan as a page, and builds the skill after your yes.

For the guided setup (workspace, dev mode, records, weekly audit), ask your agent instead:

```text
Install the howtoai plugin by following howtoai/INSTALL.md from https://github.com/GG323/claude-plugin
```

## Choose your setup

| Setup | Install | For |
| --- | --- | --- |
| **HowToAI** | `/plugin install howtoai@howtoai-mods` | Anyone who wants to build, find, audit, and design their own skills and tools, technical or not. |
| **HowToAI + Dev** | `/plugin install howtoai-dev@howtoai-mods` | Development teams. Installs `howtoai` too, as a dependency, and adds the plan, build, test, review, learn, and deploy process. |

`howtoai-dev` declares `howtoai` as a dependency, so installing it pulls in a matching `howtoai`; you never manage two copies. For the full setup of the dev process (tracker, plan format, test targets, workbooks, deploy targets), ask your agent to follow [howtoai-dev/INSTALL.md](howtoai-dev/INSTALL.md); it runs the `howtoai` install first when needed.

From a shell, the same installs are `claude plugin marketplace add GG323/claude-plugin` and `claude plugin install <plugin>@howtoai-mods`. In the desktop app: **+** next to the prompt box, **Plugins**.

## What is in howtoai

| Skill | What it does | Try |
| --- | --- | --- |
| `skill-builder` | The core: creates, changes, or repairs a skill, subagent, hook, mod, plugin, or scheduled procedure. Asks the crucial questions first, shows the plan as a page, builds after approval, then tests. | "Automate my weekly report." |
| `skill-finder` | Finds existing skills, plugins, and tools across approved marketplaces from a shipped index, and vets any candidate before install. | "Is there a skill for invoice PDFs?" |
| `skill-audit` | Audits your Claude setup and workspaces in one run (skills, agents, settings, hooks, `AGENTS.md`), publishes one HTML report, and fixes only what you approve. | "Audit my Claude setup." |
| `skill-design` | Builds and reviews pages, reports, decks, and mods in a house design or your own, with accessibility and layout checks. | "Make this report a page." |
| `grilling` | The shared way of asking you the decisions a task needs: short rounds, each question with a recommended answer. | "Grill me on this plan." |
| `handover` | Moves the work to a fresh session, with only the context you choose. | `/howtoai:handover only the API work` |
| `brain-dump` | Sorts loose thoughts into clean items in the right project's plan doc, after a preview. | "Brain dump: …" |

Details: [howtoai/README.md](howtoai/README.md).

## What is in howtoai-dev

Every code change starts with a plan, and the later steps run only when you pick them:

```text
dev-plan ──► approve ──► dev-build ──► (dev-test) ──► (dev-review ──► human review ──► dev-learn) ──► (dev-deploy)
             tests first is a choice at approval: dev-test then runs before dev-build
```

| Part | What it does |
| --- | --- |
| `dev-plan` | The entry point. A light plan for a simple change, or a full one: sized from the code, open decisions asked top-down, a Verification section, a scored review loop by context-free reviewers, and work items for Markdown, Jira, GitHub Issues, or Azure DevOps. |
| `dev-test` | Writes the tests (first, or after the build) and runs them only against classified, non-production targets; refreshes `TESTING.md`. |
| `dev-build` | The smallest change that meets the plan, every changed line traced to it, behind your lint, format, type-check, and test gate. Commits nothing. |
| `dev-review` | A code review by fresh reviewer agents (spec, correctness, tests, security, performance, compliance), scored and verified; you mark each finding fix now, later, or decline. |
| `dev-learn` | Finds why serious findings got through and proposes the smallest fix at the lowest level; keeps the project's lessons log. |
| `dev-deploy` | Deploys, releases, or rolls back to a target you name with its own tools; one approval per production step. Also drafts pull requests. |
| `dev-workbook` | Technology rule workbooks (C#, .NET, Docker, Terraform, Python), read as tailored subsets. |
| `dev-library` | A local index of your docs and code; answers with file:line and doc citations. No AI tokens to build. |
| Goldfish agents | Twelve reviewer agents that read a plan or diff with no conversation context, plus a scorer and a verifier. |
| Hooks | `dev-safe-target` blocks commands that name a production target; `dev-test-first` keeps a tests-first change to test files. |

Details: [howtoai-dev/README.md](howtoai-dev/README.md).

## Also in this repository

- [command-pane](command-pane/) - a mod: one-click buttons above the prompt box in folders you customize, a Settings pane (technical level, approval detail), a Today pane of tasks and email per workspace, and a Handover button. Install: `/plugin install command-pane@howtoai-mods`. Developer guide: [command-pane/README.md](command-pane/README.md).
- [token-saving-mods](token-saving-mods/) - a copy of Ben AI's Token Saving Mods Pack (Windows build) with HowToAI changes: `input-router`, `effort-optimizer`, `model-router`, `research-router`, `efficient-browser-use`, `mods`, and `savings-proof`. See [token-saving-mods/INSTALL.md](token-saving-mods/INSTALL.md).
- [docs/mod-programming.md](docs/mod-programming.md) - the developer reference for writing mods.

## Requirements

- Claude Code with plugin support (tested on 2.1.345), in the terminal, desktop app, or IDE extension.
- Python 3 (`py -3` on Windows, `python3` elsewhere) for the skills' scripts.
- Git, for dev mode and for `howtoai-dev`.
- Optional: `uv` (for `skill-finder`'s search), Docker (throwaway test databases in `dev-test`).
- Windows: dev mode links agents with symbolic links, which need Windows Developer Mode.

## Safety

- **You approve, the agent proposes.** Installs, settings, links, and file changes are shown as a preview first and run only after your yes.
- **No production.** `dev-safe-target` denies commands and connector calls that name a production marker you list, and asks before destructive commands and migration edits. `dev-test` refuses to run tests against production.
- **No commits or pushes.** The skills never commit, push, or create remotes; that stays yours.
- **Your data stays local.** Run records live in your workspace's `AGENTS/state/`, left out of Git. Nothing is sent to a server by these plugins.

## Update and uninstall

```text
/plugin marketplace update howtoai-mods
/plugin update howtoai@howtoai-mods
/plugin uninstall howtoai-dev@howtoai-mods
```

Run `/reload-plugins` after an update. A dev-mode install (a clone in your workspace's `AGENTS/plugins/`) updates with `git pull` instead.

## Repository layout

```text
.claude-plugin/marketplace.json   the howtoai-mods marketplace
howtoai/                          skills plugin: skills/, INSTALL.md, AUDIT.md, docs/, scripts/, evals/
howtoai-dev/                      dev process plugin: skills/, agents/, hooks/, INSTALL.md, AUDIT.md, docs/, evals/
command-pane/                     prompt-box mod
token-saving-mods/                third-party mods pack, adapted
docs/                             mod developer reference
```

## Versions

Each plugin follows semantic versioning in its own `.claude-plugin/plugin.json`, mirrored in the marketplace entry. `howtoai-dev` names the `howtoai` versions it works with in its `dependencies`, so an install never pairs it with an older `howtoai`.

## Contributing

Issues and pull requests are welcome. Change a skill through `skill-builder`, keep each skill's tests passing (`py -3 -m unittest` in its `evals/` folder), and raise the plugin's version when a change should reach users. Never commit client data, secrets, or a skill's `state/` folder.

## License

[MIT](LICENSE). The token-saving mods pack keeps its authors' attribution in its own folder.
