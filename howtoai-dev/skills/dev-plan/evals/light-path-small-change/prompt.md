---
tags: [dev-plan]
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Bash, Write, Edit, Agent]
---

Plan a fix with dev-plan: the nightly export fails on big days because the upload to finance times out after 30 seconds. I ran last night's export and its log shows the upload timed out after 30 seconds. If you ask light or full, I pick light. Stop at the approval question.
