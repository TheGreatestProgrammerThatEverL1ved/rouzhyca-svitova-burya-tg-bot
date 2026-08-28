# Planning Multi-Step Work

Use a persistent plan only when the work is large enough that one session may not finish it safely or when multiple agents/runs need to coordinate.

## When to create a plan

Create a plan when one or more apply:

- the goal spans multiple independently verifiable concerns;
- the expected diff is large or cross-cutting;
- behavior must be characterized before structural change;
- migrations or compatibility work require ordering;
- later work depends on decisions made earlier;
- several autonomous runs are likely.

Do not create a multi-phase process for a bounded one-shot task.

## What a good plan contains

A useful plan is compact and outcome-oriented.

Include:

1. **Goal** — the intended end state in observable/architectural terms.
2. **Hard constraints** — behavior, compatibility, data, deployment, or scope that must not change accidentally.
3. **Major phases** — only meaningful slices with distinct purposes.
4. **Done-when criteria** — objective acceptance evidence for each phase.
5. **Final validation** — repository-wide proving step when warranted.

Do not put low-level implementation steps in the long-lived plan unless they are actual constraints. Agents should derive implementation details from the current repository state.

## Choosing phase boundaries

Good phases:

- have one dominant concern;
- can be validated independently;
- reduce risk for later phases;
- leave the repository in a coherent state;
- are small enough that an agent does not need to repeatedly rediscover the whole repository.

Prefer ordering such as:

**stabilize behavior → extract/reshape core boundaries → migrate callers → clean integration edges → final validation**

when that ordering fits the problem.

Avoid phases based only on file count or arbitrary line counts.

## Bounded agent goals

For each run, give the agent one bounded phase rather than reproducing the entire program of work.

A good run instruction typically says:

- read the repository rules and current task plan/handoff;
- re-establish the relevant baseline;
- complete one named phase and its acceptance criteria;
- do not begin later phases;
- keep discovery focused on relevant files and direct dependencies;
- validate focused behavior during implementation and broader behavior before completion;
- update the handoff.

The detailed phase definition belongs in the repository plan, not repeated in every prompt.

## Plan maintenance

Plans are hypotheses, not contracts with stale assumptions.

An agent may split, combine, reorder, add, or remove planned work when repository evidence justifies it, provided the overall goal and hard constraints remain intact.

Update the plan when:

- a phase is materially re-scoped;
- new evidence invalidates the original sequence;
- a previously assumed requirement is proven unnecessary;
- a newly discovered compatibility risk needs its own acceptance criterion.

Do not rewrite completed history into the plan. Git history records what happened; the plan should primarily describe remaining work and durable constraints.

## Completion and stopping

A phase is done when its acceptance criteria are satisfied, not when every nearby imperfection is fixed.

Record unrelated findings for later. Do not turn a successful phase into an open-ended cleanup campaign.

Once the overall goal and final validation are satisfied, retire task-specific plan/status/audit documents unless they remain useful as durable project documentation.
