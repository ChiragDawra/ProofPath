# ProofPath project plan

Read in this order. Nothing gets built until the decisions in document 6 are settled.

| # | Document | Answers |
|---|---|---|
| 1 | [Product requirements](01-prd.md) | What are we building, for whom, and what counts as done? |
| 2 | [Architecture](02-architecture.md) | What are the parts and how do they talk? |
| 3 | [Tech stack](03-tech-stack.md) | Which tools, and why those? |
| 4 | [System design](04-system-design.md) | How does each part work? Includes the JSON contracts and database tables. |
| 5 | [App flow](05-app-flow.md) | What does the user see and do, including when things fail? |
| 6 | [Build plan](06-build-plan.md) | In what order, by whom, and what must be decided first? |

**If you are building the frontend**, start with the app flow, then the
[contracts](04-system-design.md#1-json-contracts).
