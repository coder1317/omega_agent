# OMEGA target architecture

This is a proposed design. See [current execution](OMEGA_ARCHITECTURE.md) and [roadmap](OMEGA_DEVELOPMENT_ROADMAP.md).

Keep the existing CLI and single OmegaAgent. Extend the current modules in small steps.

- **Agent** assembles a bounded turn containing user intent, relevant history, selected local evidence, provider policy and approved task scope.
- **Engine** resolves the effective model for every request and exposes completion status, provider errors and tool call identity consistently across streaming and nonstreaming paths.
- **Registry** validates arguments, enforces policy before execution and keeps structured outcomes separately from display strings. Explicit denial ends the affected action.
- **Development capability** proposes reviewable changes, stages approved edits and verifies against agreed checks. Changed scope requires renewed approval.
- **Memory and retrieval** separate session history, project indexes and the read-only vault. Local material stays within the approved inference boundary.
- **CLI** reports evidence, partial changes, remaining work and recovery options while retaining existing command names and callbacks.
