# Agent workflow

## Launch rules
Coordinator integrates the foundation into a commit before creating worker worktrees.
Use tool-provisioned isolated worktrees rooted at that commit. Use at most three workers;
initially inherit the coordinator model/settings. No recursive delegation. A reviewer
is a fresh bounded task after an implementation handoff, not an automatic extra worker.
Keep real PDFs out of briefs and worktrees; a coordinator may perform private local
validation and return sanitized findings.

## Assignment template
Issue ID/title:
Base commit and prerequisite issues:
Objective and user-visible behavior:
Read these documents/contracts:
Owned directories/files:
Shared changes that require coordination:
Acceptance criteria:
Verification commands/fixtures:
Out of scope:
Deliverable: commit ID, changed files, checks/results, limitations, follow-up issues.

## Tracking
Coordinator alone edits `work-plan.md` and `decisions.md`. State transitions:
Ready -> Assigned -> In progress -> Review -> Integrated -> Verified.
Use Blocked with a specific dependency or unanswered question. Record worker/task link
when available, base/head commits, review findings, and verification evidence.
Do not mark an issue Verified just because a worker said it was done.

## Integration
Review scoped diff and dependency changes, run issue checks, integrate into coordinator
branch, then run affected cross-module checks. Update contracts and generated artifacts
atomically. Integrate migrations serially; resolve conflicts at the coordinator.
Workers can propose contract changes but may not independently redefine shared semantics.

## Learning from the workflow
Record blocked reasons, contract changes, merge conflicts, and review defects per issue.
Use those observations to improve task size and instructions. Avoid storing raw agent
transcripts as project documentation. Write durable decisions and reproducible evidence.
