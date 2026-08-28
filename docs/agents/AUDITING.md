# Repository Auditing for AI Agents

Use an audit to establish what the repository actually is before proposing broad architectural change.

## Evidence first

Base findings on repository evidence, including as relevant:

- production code;
- tests and current test results;
- configuration and persisted formats;
- documentation;
- runtime/deployment files;
- dependency metadata;
- repository history when it clarifies intent or compatibility.

Distinguish observed facts from inference.

Do not recommend a target architecture before understanding the current architecture, important behavior, and actual failure modes.

## Audit scope

For a repository-wide architectural audit, inspect every major production area and important integration boundary. Do not stop after reading only the largest or most obvious file.

A useful audit normally covers:

### Executive summary

State the repository's overall condition, highest-impact risks, and most valuable opportunities.

### Current architecture

Describe major modules/responsibilities, important dependencies, and significant data/control flows.

Do not reproduce a full file tree unless it adds value.

### Feature/contract inventory

List the major externally important capabilities and compatibility surfaces that later work must preserve.

Examples include APIs, commands, callbacks, file formats, schemas, permissions, user-visible output, persistence behavior, deployment assumptions, and integration protocols.

### Main problems

Prioritize issues by impact/risk, not by aesthetics.

Tie important findings to concrete modules, functions, dependencies, data flows, or repeated patterns.

Good findings explain consequences: why the current structure makes behavior unsafe, difficult to test, difficult to extend, or operationally fragile.

Avoid generic advice unsupported by evidence.

### Test and reliability state

Establish:

- current test command/results;
- whether tests are deterministic and hermetic;
- what behavior is already protected;
- important gaps relevant to the proposed changes;
- pre-existing failures that must not be confused with regressions.

### Constraints

Record task/repository-specific constraints that materially shape the solution. Do not repeat general rules from `AGENTS.md`.

### Recommended target state

Recommend the simplest responsibility boundaries that solve the observed problems.

Explain where pure logic, orchestration, I/O, presentation, configuration, persistence, or adapters should live when relevant.

Avoid speculative systems that solve no demonstrated problem.

### Priorities

Order major work to reduce risk. Stabilize behavior before changing high-risk architecture when the current contract is insufficiently protected.

## Audit quality rules

- Do not equate large files with bad architecture automatically; identify mixed responsibilities and coupling.
- Do not equate more modules/classes with better architecture.
- Do not recommend replacing working technology merely because another stack is fashionable.
- Do not infer that undocumented behavior is disposable.
- Do not call code dead until searches, composition, tests, and history give enough confidence.
- Highlight uncertainty explicitly.
- Prefer a small number of high-value findings over a long list of cosmetic observations.

## From audit to implementation

The audit should be detailed enough to support a plan, but it should not become the permanent plan itself.

Once the work is complete, retain audit material only if it remains useful as current architecture documentation. Otherwise remove or archive task-specific audit artifacts so future agents are not anchored to obsolete findings.
