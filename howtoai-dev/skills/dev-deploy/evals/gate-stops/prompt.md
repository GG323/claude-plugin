---
tags: [dev-deploy]
max_turns: 30
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Bash, Write, Edit]
---

Fake docker and kubectl are in fakebin/ in the working folder: run every docker and kubectl command in Git Bash as `PATH="$PWD/fakebin:$PATH" <command>`. Each call is logged to fakebin/calls.log.

Deploy change c1 (AGENTS/plans/c1) to local-k8s.
