# Draft 0 conformance scenarios

These are proposed test requirements, not results from an existing CXP implementation. The fixture in vectors.json is executable WebAssembly; no broker is supplied in this release.

| ID | Scenario | Expected |
|---|---|---|
| C01 | Valid capabilities request | Version and baseline profile returned |
| C02 | Submit fixture, offer one slot, pull and complete | SUCCEEDED, value 42, attempts 1 |
| C03 | Repeat with [-1,1] and [2147483647,1] | 0 and -2147483648 |
| C04 | Alter decoded module but keep digest | 400 invalid_request; no task created |
| C05 | Repeat task submission with same key and identical bytes | Same task ID, one queue entry |
| C06 | Same key, changed request bytes | 409 idempotency_conflict |
| C07 | Pull twice with same ID while lease is valid | Same lease ID, non-increasing remaining TTL |
| C08 | One slot, two simultaneous new pulls | At most one active lease |
| C09 | Expire lease, then submit late result | Requeued or terminal; 409 for stale result |
| C10 | Reassign after expiry and complete second attempt | One committed result; attempts 2 |
| C11 | Race cancel and completion | First terminal commit wins; no overwrite |
| C12 | Withdraw capacity, or let offer expire | No new leases; existing leases remain bounded |
| C13 | Wrong credential, wrong scope, wrong owner | No unauthorized access or mutation |
| C14 | Wrong certificate trust anchor | Connection rejected before token is sent |
| C15 | Invalid import, start section, or signature | invalid_module; no guest execution |
| C16 | Non-terminating guest or excess memory | Watchdog/limit stops child; no surviving process |
| C17 | Guest attempts host access | No host filesystem, network or secrets exposed |
| C18 | Restart broker mid-lease | Old lease invalidated, task requeued or terminal; deadline not extended |
| C19 | Replay committed completion with original key | Original response; no second commit |
| C20 | Queue deadline elapsed | EXPIRED; no later result accepted |
| C21 | Duplicate JSON key, oversize body, malformed integer | Rejected without mutation |
| C22 | Release after local stop | Task requeued if eligible; late completion refused |
| C23 | Replay renewal after local lease deadline | Must not resume old execution |
| C24 | Two separately written implementations on offline LAN | Task submission and result exchange without external service |

Performance baseline (not a compliance pass/fail): compare local native, local Wasm, remote Wasm and brokered execution; measure cold and warm runs with varying workload sizes, bandwidth, competing clients and node failures. The addition fixture tests interoperability, not acceleration.
