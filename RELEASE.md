# CXP v0.1 — Experimental public-review release

CXP (Compute Exchange Protocol) specifies how independent systems request, offer, lease, execute and return computational work. It does not depend on a global service, specific operator, public internet access or economic policy. The project is an experimental proposal, not a registered or adopted standard.

## Release contract

- Distribution version: 0.1.0. Wire version: `draft0`; the HTTPS endpoint prefix and profile identifier remain unchanged. The original normative proposal is in SPEC.md. No wire or database migration is introduced relative to pre9.1.
- Reference roles: Python consumer, provider and broker; separately written JavaScript consumer and provider. Both providers use V8. The implementation is a restricted subset of the proposed profile, not a fully conforming implementation.
- Optional laboratory extensions: federation, cooperative credit allocation, batch workloads, calibrated scheduling and private gateway. These extensions are documented separately and are not universally required by the core protocol. Federation and cooperative settlement cannot be combined.
- Source and documentation are supplied under MIT (LICENSE). No claim of name uniqueness, formal standardization or endorsement. Review naming conflicts before publishing under this name.

## Reviewer starting points

| File | Purpose |
|---|---|
| SPEC.md | Proposed normative Draft 0 core |
| CONFORMANCE.md / vectors.json | 24 proposed scenarios and executable baseline fixtures |
| IMPLEMENTATION.md | Known differences from the proposal |
| SECURITY.md / RELEASE-READINESS.md | Threat model, constraints and open release gates |
| START-HERE.md | Private two-device quick start |
| V0.1-VALIDATION.md | Current test evidence and qualification |
| tests/ | Automated regression and smoke tests |

## Next priorities

1. Independent broker implementation and physical offline LAN interoperability across platforms.
2. Full execution profile or explicitly negotiated narrower profile; production-quality isolation and credential lifecycle.
3. Multi-day real-network and resource-pressure tests, including disconnects and crashes.
4. Independent security review and evidence-based measurement of distributed performance.

Publish the specification and source for technical review only. Do not expose the reference services publicly or accept untrusted workloads. The user must decide on publication and hosting; this archive has not been published to a repository or registry.
