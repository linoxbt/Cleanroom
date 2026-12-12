# DESIGN-N

<!-- Builder fills this in before any product code for milestone N. The Foreman gates it (spec §6). -->

## Milestone N scope
What this folder will do, and explicitly what it will not do.

## Data model
Entities, keys, and which records are append-only.

## Write paths
Each mutating operation: how it is safe to retry, and where its all-or-nothing boundary is.

## Invariants
Every invariant stated anywhere in the requirements, and how each one is enforced.

## Later milestones
One line each: how that milestone lands on this design without a rewrite.

## Offline build
Dependencies and how the folder builds with no network.

## Risks
What this design makes hard.
