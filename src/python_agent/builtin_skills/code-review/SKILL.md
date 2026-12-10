---
name: code-review
description: Use when the user asks for a code review, a review of a patch or branch, or feedback on the risks of local changes.
---

# Review a change

1. Establish the comparison and success criteria. Honor the requested base and scope. For working-tree reviews, use `git status --short`, `git diff`, and `git diff --cached`, and read relevant untracked files. For a branch or commit, use the requested range. When the target is ambiguous and changes the review materially, ask for the intended base.
2. Read the changes, their callers, related tests, and relevant project rules. Trace a concrete input, state transition, or failure through the changed behavior. Look for broken contracts, incorrect results, permission mistakes, and missing regression coverage. A finding needs a changed location and a consequence.
3. If a targeted project check can resolve an uncertainty, run the documented command through the normal approval path. Review is read-only. Record the coverage gap when execution is unavailable.
4. Lead with findings in severity order. Give each a file and line, the condition that triggers it, the impact, and the smallest correction or regression test. If there are no findings, say so and report what was reviewed and which checks actually ran.
