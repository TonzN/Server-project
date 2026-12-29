# Server 4 roadmap

[System architecture](docs/architecture.md) · [Feature demo](README.md)

1. **Development baseline** (established). Agent instructions, handoff,
   Python environment, SSH launcher, documentation and offline tests.
2. **Compatibility and refactoring**. Server 4 dispatch, contracts, dependencies
   and reconnection fixes passed isolated tests and a PyQt client check.
3. **Deployment readiness** (verified for development on 2026-12-29). Separate
   development DB, Infisical EU, shutdown authorization, event logging and
   [external WSS client test](server4/docs/drift.md).
   See [remaining production work](TODO.md).
4. **Social features** (first development build deployed 2026-12-29).
   [PyQt desktop](client/README.md), friends, invitations, private groups,
   text channels and persistent [social history](server4/docs/phase4.md).

Architecture and protocol changes need explicit approval.
