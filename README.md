# CXP v0.1 — Compute Exchange Protocol

First experimental public-review release implementing a subset of CXP Draft 0. No production or full conformance claim. **Never expose this broker to the public internet or accept untrusted workloads.**

Two separately written client/provider codebases (Python and JavaScript) share the same wire contract. The broker is Python only; both providers use the same Node/V8 runtime. They are not independent third-party implementations.

**Release version:** v0.1. **Wire version:** `draft0`. Based on pre9.1, with release identification and review documentation; no wire or database changes. See [RELEASE.md](RELEASE.md), [SECURITY.md](SECURITY.md) and [V0.1-VALIDATION.md](V0.1-VALIDATION.md).

## Quick start

Python 3.10+ with TLS 1.3, Node.js 22+ (a maintained release) and cryptography. From this folder:

```
python -m pip install -r requirements.txt
python -m cxp demo
python -m unittest discover -s tests -v
python tests/process_smoke.py
```

On Debian activate a virtual environment first. No npm dependencies. Node 22+ is required on providers, for JavaScript clients and to run the full tests. Python broker-only hosts do not require Node. Linux providers use `/usr/bin/prlimit` when present; Windows providers do not have equivalent OS-enforced host memory limits yet. Do not treat either as a security sandbox.

See `START-HERE.md` for Windows/Chromebook, `INTEROP.md` for JavaScript commands, `IMPLEMENTATION.md` for deviations and `TEST-RESULTS.md` for verified results. `SPEC.md`, `CONFORMANCE.md` and `vectors.json` are the original Draft 0 normative proposal and fixtures, unchanged. The Draft 0 baseline is unchanged; pre2 adds the experimental federation-v1 extension described in `FEDERATION.md`.

The state directory remains `~/.cxp-pre0` for credential compatibility. **Before starting a pre9 broker with an existing database, stop every old broker and make a private backup of the entire state directory.** Pre9 migrates old databases automatically, but the new database cannot be reopened by older brokers. To downgrade, restore the pre-upgrade backup. Do not initialize twice. To isolate experiments, pass `python -m cxp --state PATH COMMAND ...`. Never publish or sync this directory: it contains credentials, private keys, data and results. The JavaScript consumer/provider can run without Python if their role configuration JSON is securely provisioned manually; Python is only needed for the supplied pairing CLI and broker. Do not reuse a provider credential in two concurrent providers.

The original Python commands remain available (`python -m cxp --help`). The independent client is `node independent/cxp.cjs COMMAND CONFIG.json ...`. See INTEROP.md. No automatic decomposition of arbitrary programs, public discovery or GPU support. Pre4 adds explicit consumer-side batch workloads. Cooperative resource accounting is an optional policy; see below. Federation is directional, one-hop, and requires explicit operator authorization. See below.

MIT reference code; CXP is an experimental proposal, not an IETF standard.

## New in pre2: broker federation

```
python -m cxp federation-demo
python tests/federation_smoke.py
```

Two separate brokers exchange a workload through an explicitly authorized relay. See `FEDERATION-QUICKSTART.md` for a Windows + Chromebook setup and `FEDERATION.md` for the extension wire contract, accounting and failure semantics. The relay is a virtual provider, not a worker; no code runs on it. Pre1 clients/providers remain compatible with ordinary broker operations. `START-HERE.md` and `INTEROP.md` are the original single-broker instructions (substitute cxp-v0.1 for earlier folder paths). Never expose these prototypes publicly.

## New in pre3: reciprocal exchange

```
python -m cxp cooperative-demo
```

The optional cooperative-v1 broker policy reserves one experimental unit per active lease and transfers it on accepted successful completion. Multiple credentials can share one member account. Scheduling prefers higher-balance accounts under contention, with bounded weights. Same-account work is excluded in cooperative mode. Existing ordinary/federated databases remain compatible and unchanged; use a **new state directory** for cooperative mode. See `COOPERATIVE.md` and `COOPERATIVE-QUICKSTART.md`. Federation and cooperative mode cannot be combined yet. Units are not measured compute, and work correctness is not independently verified.

## New in pre4: batch workloads and performance measurement

```
python -m cxp benchmark --size 4000000 --chunks 8
python -m cxp benchmark --workload pi-grid --size 20000 --chunks 8
```

See `BATCH.md` for the batch SDK, optional status extension, CPU diagnostics and physical LAN experiment. The pre4 release included actual one-host runs; this release retains the pre4/pre5 comparison. Both broker runs were slower than direct local parallel execution. No public Internet connectivity or production security claim.

## New in pre5: performance and security

Atomic batch submission, bounded provider long-polling and stricter HTTP header validation. Optional Python Linux guard (`--strict-linux`) adds seccomp network syscall denial. See [PERFORMANCE-SECURITY.md](PERFORMANCE-SECURITY.md) for wire details, requirements and limitations. Windows isolation remains incomplete; trusted-lab only. See TEST-RESULTS.md for measured comparisons.

## New in pre6: calibrated allocation

```
python -m cxp allocation-demo
python -m cxp calibrate --small 500000 --large 4000000 --chunks 8 --workers 2
python -m cxp allocate --size 2000000 --chunks 8 --workers 2
```
The latter two commands use a paired, running ordinary broker with idle providers; the demo needs no existing state. The Python consumer calibrates both routes and selects broker execution only if the conservative prediction clears a 20% advantage margin. See [ALLOCATION.md](ALLOCATION.md). This is not a global optimizer, not a speedup guarantee, and not an additional sandbox. Automatic spending on cooperative brokers is disabled. Pre5 measurements are historical; see TEST-RESULTS.md for current results; see PRE6-TEST-RESULTS.md for pre6 results.

## New in pre7: private gateway transport

`python tests/gateway_smoke.py` runs a self-contained five-service-process demonstration. The new gateway, publisher and access commands provide a bounded TLS relay for private routed networks or a pre-existing access-controlled VPN. Original CXP TLS pins and role credentials remain end-to-end. See [GATEWAY-QUICKSTART.md](GATEWAY-QUICKSTART.md) and [GATEWAY.md](GATEWAY.md). No raw public exposure, NAT traversal, VPN provisioning, public discovery or stronger workload isolation. Draft 0 is unchanged.

## New in pre8: release hardening

- Exclusive local state-file ownership. Stop earlier brokers before reusing a state directory. Never delete the `.lock` sidecar, and do not share the database over a network or synced filesystem.
- Idle lease, offer, task and replay expiry is checked by the running broker even without requests.
- Explicit private IPv4 bind only; wildcard/public binds are rejected. Use the actual LAN address in both broker and client configuration, or loopback everywhere on one host. The private gateway continues to support its existing private address bindings.
- Credential registry validation, finite connection lifetime after TLS handshake, and orderly HTTP handler shutdown.
- Optional Linux guard denies additional process-signaling syscalls (not a complete sandbox).

See [RELEASE-READINESS.md](RELEASE-READINESS.md) for the concrete release gates and operator notes. Draft 0 and the core wire format remain unchanged. This release is **not ready for public deployment**. The first public experimental specification may be published as a document independently of the unsafe-to-expose reference services.

## New in pre9: durable indexed history

- Replay records and terminal results live in indexed SQLite tables rather than a continually growing in-memory JSON snapshot. Active tasks, offers, leases and cooperative policy still use a bounded active snapshot. All updates remain atomic, with WAL and `synchronous=FULL`.
- Retain up to 100,000 active + terminal tasks, including at most 500 active and 100 active per ordinary consumer. Replay admission is 100,000 records per principal and 2,000,000 total **per namespace**, with the original 24-hour minimum retention and fail-closed admission. These are engineering caps, not demonstrated capacity at their maximum.
- Automatic one-way migration from prior broker databases; use a local filesystem, stop older processes and back up first. Read-only `python -m cxp storage-info --check` reports storage counts and SQLite integrity. The command needs an initialized pre9 broker database.
- Gateway shutdown keeps closing connections tracked and aborts transports on cancellation/timeout. Optional strict Linux mode also blocks separate process creation on x86-64/AArch64 while allowing threads. No production sandbox.
- `python tests/storage_load.py --polls 50000 --tasks 1000 --workers 4` runs a self-contained synthetic storage benchmark with simulated time, independent of your actual broker. See [STORAGE.md](STORAGE.md), [TEST-RESULTS.md](TEST-RESULTS.md), and [RELEASE-READINESS.md](RELEASE-READINESS.md).

The core Draft 0 wire format is unchanged. This release is still a trusted-lab prototype, not approved for unattended or public service.
