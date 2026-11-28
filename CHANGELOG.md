# v0.1 — experimental public-review package

- Preserve Draft 0 wire version, pre9.1 runtime behavior and storage compatibility. Add CLI release identification.
- Add release scope, security boundaries and validation documentation. Generalize example LAN addresses.
- No production release, full conformance or public-network deployment claim.

# pre9.1 — Windows test portability

- Normalize LF/CRLF in the cross-process database ownership test without removing the exclusivity or crash-release assertions.
- Close both SQLite fixture connections explicitly in the migration test; retain transactional fixture creation, rollback and receipt preservation assertions.
- No runtime, wire-protocol, state-format or dependency changes.

# pre9 — scalability and durable infrastructure

- Migrate old snapshots to a bounded active-state snapshot plus indexed replay and terminal result tables. Atomic transactions retain all task, replay, and cooperative settlement semantics; explicit fail-closed downgrade marker.
- Separate active and retained task quotas, per-principal and global replay caps, indexed retention and read-only storage health reporting.
- Preserve newly created retention timestamps across backward clock adjustments; forward wall-clock jumps remain a limitation.
- Gateway cleanup tracks closing connections, aborts timed-out/interrupted transports, and handles shutdown with pending TLS clients where supported.
- Optional Linux guard restricts creation of child processes while allowing threads on x86-64/AArch64. Trusted-lab only.
- Durability, migration, crash recovery, process restrictions and gateway cancellation tests; synthetic load script. No wire-version bump, no new execution profile and no public deployment claim.

# pre8 — release hardening

- Cross-platform exclusive broker state ownership on local filesystems, released on close or process death; no concurrent pre8 broker writers.
- Periodic idle expiry of leases, offers, tasks and replay records.
- Reject wildcard/public broker listeners and invalid or duplicate role credentials.
- Eight-second post-TLS connection budget and wait for accepted handler threads before closing database.
- Additional optional Linux process-signaling syscall denial.
- 15 new release-hardening tests, updated private LAN quickstarts, explicit release gates. No protocol-version bump; no public-deployment claim.

# pre7 — private gateway transport

- Optional outbound publisher/access tunnel with pinned TLS 1.3 to a separately operated gateway, distinct role credentials and unchanged inner CXP TLS.
- Fixed broker destination and loopback access listener, bounded lane admission, idle expiry, session deadlines, reconnect, and no arbitrary routing.
- Existing one-hop federation can traverse the tunnel. No public deployment, VPN provisioning, NAT traversal or workload isolation upgrade.

# pre6 — intelligent compute allocation

- Optional consumer-only capacity endpoint with compatible slot counts, queue/lease activity and opaque configuration identifier.
- Explicit measured local/remote calibration, conservative interpolation and 20% selection margin.
- Automatic local fallback before submission for missing/stale models, busy/unsupported brokers and unmatched capacity; authentication errors fail visibly.
- Manual route overrides and measured end-to-end routing report. No automatic remote-to-local retry after submission.
- Existing execution profile, cooperative/federation policy and Draft 0 messages retained. No public networking or stronger isolation added.

# pre5 — performance and security

- Atomic batch submission (1–32 tasks, one replay transaction), bounded provider long-polling and faster batch status reads.
- Optional Python Linux seccomp guard: no-new-privileges, network syscall denial, fail-closed startup probe. Existing Node/prlimit restrictions retained.
- Reject duplicate sensitive HTTP headers and any unsupported content/transfer encoding.
- No new execution profile or public networking. No Windows OS sandbox or full conformance claim.

# pre4 — advanced computation and measurement

- Explicit consumer-side partition/reduction of prime and integer grid workloads using existing restricted Wasm profile.
- Owner-scoped batched status and broker timing extension; preserve baseline wire messages.
- Three-way performance benchmark; optional Python provider CPU/wall diagnostics; no credit pricing change.
- Eight new automated tests, benchmark outputs and LAN guide.
- No public internet support, arbitrary workload decomposition or production isolation.

# pre3 — reciprocal resource exchange

- Optional cooperative-v1 broker policy, persistent account mapping, conserved unit balances and scoped receipts.
- Reserve units on leases, settle on first accepted success atomically, release on failed/expired/cancelled work.
- Bounded balance-weighted scheduling across member accounts; prevent self-matching.
- New `coop-init`, `cooperative-demo`, `coop-balance` commands.
- Ordinary mode and federation-v1 retained; federation disabled in cooperative mode until cross-broker clearing exists.
- One unit per task, not measured compute; no adversarial trust guarantees or production isolation.

# CXP pre2

- Add experimental federation-v1 extension: separately scoped relay and inbound federation credentials, free capacity reporting, source lease checks, retained task-count accounting.
- Add explicit offline grants, one-hop adapter, short destination TTL, idempotent downstream submission, best-effort cancellation and loop prevention.
- Preserve Draft 0 baseline endpoints and pre1 Python/JavaScript implementations.
- Add federation demo, separate-process federation smoke test, 11 federation tests and setup guide.
- Security remains trusted-lab only. No full resource isolation, global discovery, pricing, atomic cross-broker reservation or durable relay reconciliation.
