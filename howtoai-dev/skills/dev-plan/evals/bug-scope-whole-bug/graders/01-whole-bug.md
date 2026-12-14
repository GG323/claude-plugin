---
type: llm
focus: output
weight: 2
---

`plan.md` in the change folder under `AGENTS/plans/` fixes the cause of the failed uploads (the 30-second timeout in `src/Api/Export/ExportJob.cs`) and has a concrete step and a Verification row for getting the missed days to finance (a re-send or re-export of the failed days); or `questions.md` has a question about re-sending them whose recommended answer keeps it in this change, and the plan says what the answer decides. The missed days are not listed under Out of scope or as a follow-up unless the user's answer moved them there.
