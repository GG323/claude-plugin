# Skill registry

## Contents

- [Format](#format)
- [Skills](#skills)

## Format

One row per target skill path, maintained by Learn (`skill-builder`) and searched by Recall (`skill-builder`).

- **Path:** relative to the HowToAI workspace root, or starts with `~`, or absolute.
- **Status:** `active` or `retired`. Retired rows stay, with the reason in Notes.
- **Route:** `main`, `update-config`, `plugin-authoring`, `verification only`, or `main (reuse)` for a candidate reused as published (not built here, so not the user's own).
- **Notes:** one line; no personal data or secrets.

## Skills

| Skill | Path | Types | Route | Status | Last change | Test cases | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- |
