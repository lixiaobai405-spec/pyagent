---
name: verify-change
description: Use when the user asks to verify a change, run relevant tests or builds, collect acceptance evidence, or confirm that a fix works.
---

# Verify a change

1. Identify the behavior to verify from the user's acceptance criteria, changed files, and project instructions. Use the project's configured environment and normal command approval.
2. Choose the execution path.
   - **Named checks available.** Call `verification_status` to list names, requirements, and current receipts. Run each required check that needs a fresh passing receipt through `verify_project`. Run optional checks when relevant or requested. The first named run engages the required-check gate for this turn, even when that first check is optional. Run named checks one at a time.
   - **No named configuration.** Use the project's documented test, lint, typecheck, or build commands that cover the change. Use `bash` with an `arguments` array for a single process so its exit code is captured. If there is no trustworthy command or the environment is unavailable, report the unverified behavior and the missing prerequisite.
   - **A named configuration exists but the tools are absent.** Report that the current session has not loaded those checks. A new session reads the configuration on startup, and `--verify` requires at least one required check. Keep named evidence outstanding until its own receipt exists.
3. When a check runs in the background, use the returned task ID with `wait_background` or wait for the matching completion notification. For named checks, read `verification_status` again. Use the named receipt's status, report counts, and skip reasons when present. A required report that did not refresh leaves the check `incomplete`, even with exit code zero. Rerun an affected check after a fix or when its declared inputs make its receipt `stale`.
4. Report each check or command, its actual result, and the evidence available, such as the exit code, run ID, report counts, or log artifact. Distinguish passed, failed, skipped, and unverified coverage. Claim acceptance only for the behavior supported by current evidence.
