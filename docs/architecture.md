# Architecture

The application follows an inward dependency direction:

```text
presentation → application → domain
```

The arrows show compile-time dependencies: presentation calls application
use cases, and application use cases depend on domain entities and contracts.
In this codebase, the application layer is organized under `use_cases/`.

The domain is the innermost layer. It contains business rules and contracts
and does not depend on presentation, application, or infrastructure details.
Infrastructure adapters implement domain contracts (for example,
repositories) and are wired into use cases at the application boundary.
Frameworks, transport schemas, and persistence details must not leak into
domain rules.
