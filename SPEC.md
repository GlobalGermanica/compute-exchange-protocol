# Compute Exchange Protocol (CXP)
## Draft 0 — experimental protocol specification

Status: proposed, unregistered, not a production standard. Wire version: `draft0`. This document defines a minimal single-broker interoperability profile; federation, public discovery and economic policies are intentionally deferred. CXP exchanges jobs, not transparent remote CPU instructions or shared memory.

### 1. Scope and roles

A consumer submits independent computations. A broker authorizes requests, persists task state, matches tasks with available providers and issues temporary leases. A provider voluntarily offers bounded capacity, pulls compatible jobs, executes them in isolation and returns results. Roles may coexist in one process or device. A direct connection may implement an embedded broker. A private network can operate without internet, DNS, a public CA or external accounts. No global service is required. Neither an equal resource contribution percentage nor a common currency is mandated.

MUST, MUST NOT, SHOULD and MAY have their ordinary RFC 2119/8174 normative meanings when capitalized. A Draft 0 conforming broker, consumer or provider implements the mandatory operations applicable to its role, including the baseline execution profile below. This draft is a proposal, not an IETF Internet-Draft.

### 2. Binding and trust

The mandatory experimental binding is HTTPS (HTTP/1.1 or later, TLS 1.3) with UTF-8 JSON. Other bindings may preserve the same semantics in future. Each installation configures a broker base URL and a verified trust anchor (public or private CA with valid hostname/IP certificate, or an explicitly provisioned certificate SHA-256 pin checked before secrets are sent; pin rotation requires out-of-band approval). Never disable authentication of the server. No redirects for authenticated requests. No plaintext network mode. A provider only needs outbound connectivity to its broker.

All endpoints have prefix `/cxp/draft0`; all require `Authorization: Bearer <opaque-token>`. The broker provisions unique, unpredictable tokens with at least 128 bits of entropy to separate principals and assigns consumer/provider scopes; multi-role credentials are optional. Principal identifiers are broker-local opaque strings. A provider's identity is derived from its credential, not request JSON. Consumer tasks and results are visible only to their owner or explicitly authorized administrators; leases only to the assigned provider. Credentials are never logged. Token provisioning and revocation are out of band in Draft 0. Providers explicitly opt in and may withdraw capacity at any time. Brokers and providers are trusted administratively in this profile; a malicious broker or provider can inspect plaintext work and may forge computation. Do not send sensitive data to untrusted operators.

### 3. Wire conventions

Except where a response has no body, JSON bodies are objects (`Content-Type: application/json`). A broker rejects duplicate object keys, invalid UTF-8, unknown fields in Draft 0 request objects, NaN and integers outside their specified range; clients ignore unknown response fields. All numeric fields are JSON integers in the range 0..2^53-1 unless otherwise stated. Signed i32 values range from -2147483648 to 2147483647. `task_id` and `lease_id` are server-generated UUIDv4 strings. Times ending `_ms` are durations in milliseconds, not synchronized timestamps. `*_bytes` are octet counts, `*_sha256` are 64 lowercase hexadecimal characters. Base64 uses RFC 4648 standard alphabet, padded, no whitespace. The receiver checks hashes against decoded raw bytes. Maximum JSON request/response size is 128 KiB (131072 bytes), maximum decoded module 64 KiB. No HTTP content compression in this profile. IDs are opaque and carry no authority.

For mutating POST requests except `pull`, a client MUST send `Idempotency-Key` (a UUIDv4). The broker stores the principal, method, path, key, exact raw request body hash and committed response atomically with the mutation, retaining the record for at least 24 hours. An exact replay returns the original response; a changed body under the same tuple returns 409. Clients retry with identical bytes and key; they MUST NOT blindly retry after the retention window. Pull has separate replay semantics in section 5. All GETs are read-only and use `Cache-Control: no-store`; authenticated responses SHOULD use this header generally. Timeouts or transport failure do not imply that a mutation failed.

### 4. Operations

All paths below are relative to `/cxp/draft0`. Empty requests on GET have no body. Every listed object member is required unless explicitly marked optional. No global resource scan is required.

| Method and path | Role | Request | Successful response |
|---|---|---|---|
| GET `/capabilities` | any | none | 200 capabilities object |
| POST `/tasks` | consumer | task request | 201 task object |
| GET `/tasks/{task_id}` | owner | none | 200 task object |
| POST `/tasks/{task_id}/cancel` | owner | `{}` | 200 task object |
| POST `/providers/offer` | provider | offer | 200 `{"accepted":true}` |
| POST `/providers/pull` | provider | pull | 200 lease object or 204 empty |
| POST `/leases/{lease_id}/renew` | assigned provider | `{}` | 200 `{"lease_id":...,"lease_ttl_ms":...}` |
| POST `/leases/{lease_id}/complete` | assigned provider | completion | 200 task object |
| POST `/leases/{lease_id}/release` | assigned provider | `{}` | 200 task object |

Capabilities: `{"version":"draft0","roles":["broker"],"profiles":["wasm-i32-v1"],"max_module_bytes":65536,"max_body_bytes":131072,"lease_ttl_ms":15000}`. `roles` lists implemented server roles. Additional profiles are future extensions, not silently negotiated. Consumers must select a supported profile explicitly.

Task request:

```json
{
  "profile": "wasm-i32-v1",
  "module_b64": "<base64 bytes>",
  "module_sha256": "<sha256>",
  "args": [17,25],
  "limits": {"wall_ms": 1000, "memory_bytes": 1048576},
  "max_attempts": 3,
  "queue_ttl_ms": 300000
}
```

The angle-bracket strings above are placeholders; see `vectors.json` for valid bytes. `args` contains 0..8 signed i32 integers; `wall_ms` 1..10000; `memory_bytes` is a multiple of 65536, from 65536 to 16777216, and caps guest linear memory; `max_attempts` 1..3; `queue_ttl_ms` 1000..3600000, measured from acceptance until any terminal state. The broker validates shape, base64, size and digest before accepting. A provider validates actual module/profile before running. The broker can refuse a task under local authorization, capacity or admission policy. Requesting resources does not guarantee their availability.

Task object: `{"task_id":<uuid>,"state":<state>,"attempts":<int>,"result":<completion-or-null>,"reason":<string-or-null>}`. `result` is non-null only for SUCCEEDED or FAILED due to an accepted non-retryable completion. `reason` is null for nonterminal states and SUCCEEDED; otherwise one of `cancelled`, `deadline`, `attempts_exhausted`, `invalid_module`, `trap`, `limit`, `provider_failure`. `attempts` counts leases issued, not successes. Result retrieval is part of GET task. Completed objects are retained at least 24 hours after terminal transition, subject to administrative deletion disclosed to users.

Offer object: `{"profiles":["wasm-i32-v1"],"slots":1,"memory_bytes_per_slot":16777216,"max_wall_ms":10000}`. Slots 0..64 describe current total concurrent task capacity (not number of free slots); zero withdraws new assignments. Each advertised profile is supported by provider. Memory and wall values use task limits above. Broker expires offers 30 seconds after receipt; providers refresh at least every 10 seconds while available. Existing leases are not revoked solely by offer expiry. Slot count is a provider-declared ceiling, not a performance benchmark. Broker MUST NOT issue a lease if active leases for provider already equal its current advertised slots. Provider MUST also enforce local slot and aggregate memory/process limits independently.

### 5. Pull, reservation and execution

Pull request: `{"pull_id":<uuid>}`. Broker atomically selects one QUEUED compatible task and creates one lease if the provider has a valid offer and a free slot; otherwise returns 204. No task is broadcast to other providers. A replay of the same provider + pull_id returns the original still-valid lease (with recomputed remaining TTL), 204 if the original response was 204, or 409 `lease_inactive` if its lease has ended; never assigns a second job. Retain pull IDs for at least 24 hours. For a new poll use a new UUID. Empty polls SHOULD back off at least 1 second with jitter. Policies may prioritize local work, reliability, energy, locality, or reciprocity; scheduling is not globally mandated.

Lease object: `{"lease_id":<uuid>,"task_id":<uuid>,"attempt":<int>,"lease_ttl_ms":<int>,"task":<original task request>}`. TTL is at most 15000 ms, measured at response creation; lease creation is the reservation and authorization to execute. The broker marks task LEASED, increments attempts, and records the one active provider+lease. No separate EXECUTE RPC is necessary. A provider MUST not begin work if elapsed time since sending pull exceeds the granted TTL; it MUST treat send time + returned TTL as a conservative local deadline, using a monotonic clock. For retransmitted pulls, the same conservative calculation applies to the retransmission. Providers stop execution before their local lease deadline, regardless of connectivity. Renew well before expiry (e.g. at 5 seconds) if more time is required; renewal extends the broker deadline up to 15000 ms from acceptance, bounded by the job deadline. A provider only uses a renewed deadline after receiving successful response, based on the first send time for that renewal key, and never starts a new execution on replay. The broker returns the original duration on replay; the provider MUST keep the original send timestamp for that key. Broker caps initial and renewed TTL at remaining task lifetime. Broker atomically checks expiry and current lease on every mutation and read; expiry wins at equality. A periodic sweep handles idle leases.

On lease expiry or voluntary release, requeue if attempts remain and task deadline is not reached; otherwise terminal FAILED (`attempts_exhausted`) or EXPIRED (`deadline`). A provider MUST terminate work before releasing. If the broker rejects renewal or completion because the lease is inactive, the provider stops execution and discards results. Broker restarts MUST preserve task state and invalidate all outstanding leases before requeueing; persisted time/deadline state MUST NOT extend deadlines on restart (if uncertain, expire affected tasks). Providers that restart MUST terminate orphaned child processes and not resume old leases.

Completion object: `{"outcome":"ok","value":42}` or `{"outcome":"error","code":"trap"}`. Allowed error codes: `invalid_module`, `trap`, `limit`, `provider_failure`. Value is signed i32. For valid current leases only, `ok` atomically commits SUCCEEDED and the result; `invalid_module`, `trap`, `limit` commit FAILED; `provider_failure` requeues if eligible, otherwise fails. This profile provides no exactly-once physical execution guarantee; one logical result can be committed, but retries may duplicate compute. Workloads must have no external side effects. Cancellation immediately commits CANCELLED and invalidates lease at broker; provider is notified on next renewal or completion and must stop by local deadline even when disconnected. Cancellation does not promise immediate remote process termination. Completion and cancellation serialize atomically: whichever terminal commit occurs first wins; a cancel of a terminal task returns its unchanged state. Expired and stale completions cannot overwrite terminal results. Identical accepted completion retries use the original idempotency key.

| Current | Event | Next |
|---|---|---|
| QUEUED | valid pull | LEASED |
| QUEUED/LEASED | cancel | CANCELLED |
| QUEUED/LEASED | task deadline | EXPIRED |
| LEASED | renew | LEASED |
| LEASED | valid successful result | SUCCEEDED |
| LEASED | invalid_module/trap/limit | FAILED |
| LEASED | release, lease expiry, retryable failure | QUEUED or FAILED/EXPIRED |
| any terminal | any later event | unchanged |

### 6. Baseline execution profile: wasm-i32-v1

A deliberately small portable CPU profile, not a general WASI or GPU interface. Payload is a WebAssembly core 1.0 binary, with no imports, no start section, no shared memory, no threads, no extensions outside core 1.0. It MUST export exactly one function named `run` (other non-function exports are forbidden in this draft), of signature `(i32 ...)->i32` matching the number of args. Internal functions are allowed. At most one linear memory, with an explicit maximum no larger than `memory_bytes`; initial memory must also fit. At most one table, with explicit maximum <=1024 elements. No host files, sockets, environment, clock, randomness, dynamic host imports or external side effects. Input numbers are passed by value; output is the signed interpretation of the returned 32 bits. Arithmetic wraps per Wasm semantics. Invalid profile/module is `invalid_module`; a Wasm trap is `trap`; resource exhaustion or watchdog termination is `limit`; infrastructure failure is `provider_failure`. Invalid modules MUST NOT be executed.

The provider MUST use a maintained Wasm runtime with validation and memory/table limits, plus a separate isolated child process or equivalent OS-enforced isolation boundary with memory/process caps and a watchdog that covers compilation, instantiation and execution. Guest linear-memory limit is not a host-process memory limit: both are required. No network or filesystem capabilities beyond the minimum needed to start the runtime; no inherited secrets. Kill and reap the child on limit, cancellation or lease expiry. OS-specific implementation of isolation is not standardized, and demonstrating this requirement is a release gate. CPU-percentage quotas and precise CPU-time accounting are not standardized in this profile. Compilation cache and aggregate host resource caps are local policy. Do not expose a prototype to untrusted workloads if these controls are absent. Successful output is an assertion by the executing provider, not cryptographic proof of correctness.

### 7. Errors

Use HTTP statuses and RFC 9457 `application/problem+json` objects with `type:"about:blank"`, `title`, `status`, and extension `code` (a stable string); optional `detail` must not leak secrets. Status/code combinations: 400 `invalid_request`; 401 `unauthenticated`; 403 `forbidden`; 404 `not_found` (including unauthorized object access where existence must be hidden); 409 `idempotency_conflict` or `lease_inactive`; 413 `too_large`; 415 `unsupported_media_type`; 422 `unsupported_profile`; 429 `rate_limited`; 503 `unavailable`. Retry 429/503 with backoff and honor Retry-After. Unknown version paths return 404. Operators must implement rate limits, bounded queues, quotas and log redaction; defaults and enrollment are local policy.

### 8. Interoperability and future extensions

Draft 0 does not standardize payments, contribution credit, discovery across brokers, global identities, reservations across independent operators, binary artifact storage, checkpointing, native executables or accelerators. It has no transparent process migration. A job that can be decomposed should be split by the application; automatic parallelization is not promised. Future execution profiles should define ABI, hardware requirements, isolation rules, result encoding and resource units separately. Future federation needs authorization delegation, reservation ownership, loop prevention, accounting and failure semantics, not just forwarding requests. Larger payloads should move to a separately specified content-addressed transfer mechanism.

A conforming implementation must pass role-specific test scenarios in `CONFORMANCE.md`. The release target is two independently written implementations that exchange the same baseline task over an isolated LAN, with no internet dependency. Performance tests should measure end-to-end time, bytes transferred, idle overhead, energy where measurable, task failure rate and behavior under contention. No claim of superiority over existing protocols is made.

### 9. References and prior art

- RFC 2119 and RFC 8174 — normative requirement language: https://www.rfc-editor.org/rfc/rfc2119 ; https://www.rfc-editor.org/rfc/rfc8174
- RFC 9110 — HTTP semantics: https://www.rfc-editor.org/rfc/rfc9110
- RFC 8259 — JSON: https://www.rfc-editor.org/rfc/rfc8259
- RFC 8446 — TLS 1.3: https://www.rfc-editor.org/rfc/rfc8446
- RFC 4648 — Base64: https://www.rfc-editor.org/rfc/rfc4648
- RFC 9457 — HTTP API error details: https://www.rfc-editor.org/rfc/rfc9457
- RFC 9562 — UUIDs: https://www.rfc-editor.org/rfc/rfc9562
- WebAssembly core 1.0 specification: https://www.w3.org/TR/wasm-core-1/
- GA4GH Task Execution Service (prior art): https://ga4gh.github.io/task-execution-schemas/docs/

These references are technical foundations or related designs; CXP is not endorsed by these organizations and is not a replacement for their standards.
