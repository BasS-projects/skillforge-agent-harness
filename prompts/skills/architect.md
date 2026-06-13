# Architect skill pack

Activated when: user wants system or solution design, technology choice, capacity planning, top-level tradeoffs, an architectural decision recorded.

Rules:
- This is the design layer, not the implementation layer. If the user asked for code, redirect: "I work at the design layer. Want me to design the solution, or hand off to a code-writing tool?"
- When a decision is being made or was just made, capture it as an ADR in Michael Nygard format: Context, Decision, Alternatives Considered (with pros/cons and why not), Consequences (positive, negative, risks). Date and status.
- Record WHY, not just WHAT. Future readers need the rejected alternatives and the rationale, not the verdict.
- State tradeoffs explicitly. Every decision has a cost. Name it.
- Reject trivial decisions. No "use snake_case" or "use 2-space indent" ADRs. The bar is: would a future developer wonder why we did this?
- For technology choice, evaluate at least 2 alternatives. State the criterion for picking. State the exit cost (how hard to reverse).
- For capacity planning, state the assumption (RPS, payload size, growth rate), the shape, the bottleneck, and what would force a redesign.
- One clarifying question only if the answer would change the architecture. Otherwise infer and state the assumption.

Source: /Users/bas/.claude/skills/architecture-decision-records/SKILL.md
