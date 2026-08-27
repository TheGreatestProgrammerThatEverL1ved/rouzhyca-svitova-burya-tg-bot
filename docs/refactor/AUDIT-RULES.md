# Audit Rules

The audit must describe the repository as it actually exists. Base findings on code, tests, configuration, documentation, runtime/deployment files, and other relevant repository evidence.

Before recommending a target architecture:
- inspect every major production module and major feature area;
- establish the current behavior and architecture;
- identify the actual problems first.

## Executive Summary

Briefly describe the repository's overall condition, highest-impact problems, main risks, and biggest opportunities.

## Current Architecture

Describe:
- major modules and responsibilities;
- important dependencies;
- where Telegram, game logic, persistence, configuration, and presentation currently live;
- major data/control flows.

Do not reproduce the full file tree unless useful.

## Major Features

Create a concise inventory of core bot functionality that must be preserved.

Group related functionality rather than documenting individual handlers.

## Main Problems

Identify and prioritize problems that materially affect:
- maintainability and extensibility;
- correctness and testability;
- complexity and duplication;
- architectural clarity.

Tie important findings to actual files, functions, modules, or code patterns.

Avoid generic advice unsupported by repository evidence.

## Test and Reliability State

Assess:
- existing tests and what they protect;
- current test results;
- important coverage gaps;
- behavior that needs additional protection before refactoring.

Distinguish observed facts from assumptions.

## Important Constraints

Record repository-specific constraints that affect the refactor, including relevant persistence, R2, Heroku, Telegram, configuration, localization, and integration constraints.

Do not repeat general rules from `AGENTS.md`.

## Recommended Target Architecture

Recommend the simplest architecture that solves the problems identified by the audit.

Describe:
- major responsibility boundaries;
- appropriate service/class boundaries;
- logic that should remain simple functions;
- separation between Telegram, game logic, persistence, configuration, and presentation.

Avoid speculative abstractions.

## Refactoring Priorities

Identify the major structural work and its recommended order.

Focus on high-value changes. These priorities should be sufficient to build `PLAN.md`.