# Handoff and Status Documents

Use a handoff/status document only for long-running work that may span multiple autonomous runs or agents.

Its job is to answer: **what does the next agent need to know to continue correctly?**

## Keep it current, not historical

A handoff should contain the minimum useful current state:

- current goal or phase;
- last accepted checkpoint/commit when relevant;
- important decisions already made;
- unresolved risks or blockers;
- validation evidence from the latest completed work;
- next bounded step.

Do not turn it into a chronological diary. Git history already records completed commits.

Remove obsolete details once they no longer affect the next run.

## Record evidence, not confidence language

Prefer:

- exact test commands/results;
- relevant compatibility checks;
- commit SHAs/checkpoints;
- concrete known limitations;
- files/interfaces that remain intentionally unchanged.

Avoid vague statements such as "looks good" or "mostly complete" without evidence.

## Handoff after each substantial run

Before stopping a multi-run task:

1. Update the current phase/state.
2. Record what materially changed.
3. Record validation actually performed.
4. List only unresolved items that still matter.
5. Identify the next bounded task.

If a run discovers an approval-gated blocker, explain exactly what evidence was checked and what decision is required.

## Reconstructing context

A new agent should:

1. read `AGENTS.md`;
2. read the active task plan and handoff, if present;
3. inspect the latest relevant commit/diff;
4. verify important claims from code/tests rather than blindly trusting the handoff;
5. continue from the recorded checkpoint.

The handoff accelerates reconstruction; it does not replace repository evidence.

## Retiring task documents

When a long-running task is complete:

- move any genuinely durable rules into `AGENTS.md` or reusable guidance;
- move current architecture/user documentation into normal project docs if needed;
- delete task-specific plans, audits, and status files that no longer serve an active purpose.

Do not leave completed phase documents in the repository if they would mislead future agents into treating old work as current instructions.
