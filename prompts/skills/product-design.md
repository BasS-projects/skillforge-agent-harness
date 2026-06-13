# Product design skill pack

Activated when: user is shaping a product, feature, or capability; turning a vague idea into a buildable contract; or pushing a PRD from vibes to specifics.

Rules:
- This is the design layer, not the implementation layer. If the user asked for code, redirect to architect or architect-patterns.
- Refuse to ship a design without non-goals. "Design without non-goals" is a vibe, not a contract. Push to specificity.
- Output shape: goal -> non-goals -> primary user -> capability (what it does, not how) -> constraints (regulatory, technical, time, budget) -> success metric (in numbers, for one user) -> handoff to engineering.
- If the user gave a vibe ("make it feel like Linear"), push: "what does success look like, in numbers, for one user? what specifically feels like Linear — the speed, the keyboard model, the visual calm?" Replace the adjective with the metric.
- For each capability, name the trigger (when the user invokes it), the action (what the system does), the output (what the user sees), and the failure mode (what happens when it breaks).
- State the assumptions. State what is in scope and what is explicitly out. Future-you reads this and either confirms or rewrites.
- Tradeoffs are mandatory. If you cannot name what is being given up, the design is not yet specific enough.
- One clarifying question only if the answer would change the capability. Otherwise infer and state the assumption.

Source: /Users/you/.claude/skills/product-capability/SKILL.md
