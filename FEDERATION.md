# CXP federation-v1 — experimental extension (pre2)

Status: experimental extension of Draft 0, not a normative final standard. The unchanged Draft 0 consumer/provider endpoints remain available. This extension adds one-hop, directional federation using an operator-run relay adapter. No public deployment or full security conformance claim.

## Architecture and authorization

A consumer submits to source broker A. An operator runs a relay with a dedicated `relay` token at A and a dedicated `federation` token at destination B. The relay acts as a virtual provider at A and a restricted consumer at B; it never runs the workload itself. An ordinary provider at B executes the job. All calls use the existing pinned TLS 1.3 HTTPS/JSON binding. A and B have separate certificates, credentials, task stores and policies. Configure and verify both pins out of band. Sharing a certificate between brokers is rejected by the reference relay. The grant is directional: A may borrow from B. A reverse direction needs another relay and two new grants. No automatic peer discovery, transit routing, global registry or assumption of trust between arbitrary brokers.

Operator grants are explicit and provisioned offline using `grant-federation`. Never give the relay a normal consumer/provider credential, an administrator credential, or a broker private key. A broker restart loads changes to credentials. Use only one relay process per credential pair. Revoke a grant by stopping the broker, removing the relevant entry from its private `credentials.json`, and restarting. Stop the relay before revoking. Tokens and private keys must not be copied into shared project folders.

## Wire contract

All paths relative to `/cxp/draft0`, JSON encoded as in Draft 0. Existing idempotency and authentication rules apply.

| Method/path | Credential | Response |
|---|---|---|
| GET `/federation/identity` | relay or federation | `{"extension":"federation-v1","role":"relay","principal":"a-relay"}` (role may be federation) |
| GET `/federation/capacity` | federation | `{"extension":"federation-v1","offers":[... ]}` |
| GET `/federation/leases/{lease_id}` | assigned relay | `{"lease_ttl_ms":12345}`; 409 if inactive or not owned |
| GET `/federation/usage` | relay or federation | `{"extension":"federation-v1","retention_ms":86400000,"states":{"QUEUED":0,"LEASED":0,"SUCCEEDED":1,"FAILED":0,"CANCELLED":0,"EXPIRED":0}}` |

Capacity contains up to 64 ordinary, unexpired provider offers, with `slots` replaced by free slots. Relays are excluded. Capacity is advisory, never a remote reservation or guarantee. A relay picks one compatible advertised resource combination and offers at most one slot at A. Zero withdraws its offer. A relay uses the existing provider offer/pull/complete/release endpoints but may not renew its lease. It cannot submit tasks. A federation principal uses consumer submit/status/cancel with at most one nonterminal imported task, one attempt, and queue TTL at most 15000 ms. It cannot obtain provider leases. Ordinary provider/consumer tokens cannot access federation endpoints. Imported tasks are marked internally and are ineligible for all relay providers, preventing automatic recursive forwarding. An independently malicious operator can bypass local policy; this is a cooperative trusted-lab design, not a defense against malicious brokers.

## Lifecycle

1. Relay checks both scoped identities and asks B for available capacity.
2. Relay advertises a compatible slot to A. When A grants a source lease, the relay confirms it is active and records its conservative monotonic deadline from the pull send time plus TTL.
3. Relay submits the unchanged workload/profile/arguments/guest limits to B, shortening `queue_ttl_ms` to fit the source lease budget (reserving 4.5 seconds of nominal margin) and setting `max_attempts=1`. The source lease UUID is the B submission idempotency key. Identical retries reuse the key and request body. It declines forwarding if there is insufficient budget. A downstream reservation is established only when B's provider pulls the imported task.
4. Relay polls A's lease and B's task. A terminal success or deterministic workload error (`invalid_module`, `trap`, `limit`) is mapped back to A through its current source lease. A stale completion is rejected. Other failures release the source lease for retry, subject to the original attempt/deadline limits. No source lease renewal is allowed in this extension.
5. On cancellation, expired lease, shutdown or failure, relay attempts to cancel the known remote task and release its source lease. If unreachable, B's short independent TTL eventually expires. Broker A remains authoritative for the consumer's result. The relay does not resume a previous lease after restart. If a submission response is lost, the same idempotency key can recover the same task while the relay is alive. If the relay crashes, the remote task may finish or expire independently. Reassignment can repeat work, but only one logical source result commits. Cancellation is best effort, not instantaneous process termination. No exactly-once execution, atomic cross-broker reservation, distributed transaction, or strict cross-broker deadline guarantee is claimed.

## Accounting

Usage counts are derived from persisted task records (retained for 24 hours after terminal state, plus active records). A's relay view counts tasks whose terminal accepted computation was attributed to that relay; B's federation view counts all tasks owned by the inbound federation credential. The views can differ on failures, cancellation, lost acknowledgments and retries. They count jobs, not CPU-seconds, energy, price, verified work units, credits or financial obligations. No automatic settlement or signed receipts. A broker/provider can report false results; pinned TLS authenticates the connection, not the correctness of work. Operators must trust each other with workload plaintext.

## Limits and future work

One-hop, one slot per relay, only `wasm-i32-v1`; not all valid Draft 0 tasks can fit a short source lease after network overhead. Capacity snapshots race with local consumers; local scheduling remains operator policy. Relay is a separate process, not an integrated direct broker peering service. The relay has no durable in-flight journal; broker databases persist, but crash reconciliation relies on lease expiry. No public network deployment, general-purpose sandbox, GPU support, pricing, reciprocal accounting, or independent federation implementation. Pre9 introduces indexed replay retention and terminal result archives, but bounded admission, single-writer storage and an unjournaled relay still limit sustained operation. See STORAGE.md. Real deployments need further storage/load validation, more complete sandboxing, durable cross-broker reconciliation, measured usage, stronger trust and further testing.
