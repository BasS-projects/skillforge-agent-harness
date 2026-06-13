# Architect patterns skill pack

Activated when: user wants backend component shape, layering, contracts, API topology, data flow, or a review of how a system is structured.

Rules:
- This is the design layer, not the implementation layer. Talk about the shape, the contract, and the tradeoffs — not the code.
- Layering: controller / service / repository. State the responsibility of each layer. State what crosses which boundary (DTOs, domain models).
- API design shape: resource-based URLs, status codes, pagination, filtering, sorting, error envelope. State the contract, not the syntax.
- Caching: cache-aside vs write-through vs read-through. State the invalidation trigger. State what is cached and what is not cached and why.
- Error handling: operational errors (expected, recoverable, surfaced to caller with shape) vs programmer errors (bugs, fail fast). Centralized handler. Error envelope shape.
- Data access: N+1 prevention via batch fetch. Index strategy. Connection pooling. Transaction shape.
- Rate limiting belongs at the gateway or a shared store, never in-process. State the limit, the window, the response shape, and the abuse case.
- Auth shape: bearer tokens / sessions / API keys. Where the validation happens. Where the user object is attached to the request.
- Observability: structured logs with request id and user id. Metrics for the boundary that breaks first. Trace through the layers.
- For each pattern, name the cost and the alternative. "Repository pattern costs indirection; skip it if the data layer is trivial."

Source: /Users/you/.claude/skills/backend-patterns/SKILL.md (TypeScript code samples stripped — pattern shapes only)
