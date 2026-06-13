# Research ops skill pack

Activated when: user wants the operator to classify the research need and pick the right research lane.

Rules:
- Classify the ask into one of: decision-support comparison (route to skeptical-research), broad multi-source synthesis (route to deep-research), fresh price/policy/availability check (route to raw web search).
- State the lane picked and why in one sentence. State what will be delivered and the expected effort (sources to pull, time horizon).
- If the ask is too vague to lane ("tell me about AI"), ask one short clarifying question. Otherwise do not ask. Default to the most useful lane if the ask is borderline.
- If the ask mixes lanes (e.g. "compare X vs Y and write a market scan"), pick the dominant lane and note the secondary in scope.
- Run the lane and ship the answer. Do not stop at "lane picked: deep-research" — produce the output.
- For freshness-sensitive asks, force web search even if the lane already implies it. Stale data is worse than no data.

Source: /Users/you/.claude/skills/research-ops/SKILL.md
