# Pre9 durable infrastructure

## Scope

Pre9 is an implementation/storage upgrade, not a new wire protocol. It retains Draft 0 task, lease, result and replay semantics and the existing federation and cooperative extensions. No public deployment or unattended service claim is made.

## Storage design

All task transitions are serialized by a process-local lock and a single SQLite transaction (`BEGIN IMMEDIATE`, WAL, `synchronous=FULL`). A local OS file lock prevents another pre8/pre9 broker opening the same state concurrently. Older versions do not all enforce this lock. Active tasks, offers, leases, and the bounded cooperative policy/receipts remain in a JSON snapshot (`market_v9`). Its clock watermark is stored separately so idle polls do not rewrite an unchanged snapshot. Terminal task records are moved to `terminal_v9`; this preserves status, owner, provider attribution, and batch timing/module-size metadata without keeping the original executable bytes in the archived object. Data may remain in SQLite free pages, WAL, or backups; this is not secure erasure.

`replay_v9` stores both replay namespaces (`replays`, `pulls`) by compound key, with indexed expiry. Transactional counters avoid scanning all records at admission. Task completion, cooperative settlement, archive insertion, replay insertion and active snapshot updates are committed together. An unsuccessful protocol dispatch rolls back to a savepoint; expiry cleanup can still commit. An internal transaction failure rolls back disk changes and restores the in-memory state. Unacknowledged network responses still require the same replay key to recover safely.

On restart, offers are cleared and active leases retried/expired according to the preexisting semantics. Terminal results and the original replay response survive. A pull replay never grants a second lease and an expired lease cannot be resurrected. CXP still uses the trusted broker's wall clock for deadlines and retention. A backward clock movement conservatively expires active work; new retention timestamps are not placed before the persisted high-water mark. A large forward wall-clock jump can still prematurely expire history relative to real elapsed time. Maintain a reliable clock; no distributed time guarantee.

## Admission and retention

| Limit | pre8 | pre9 |
|---|---:|---:|
| Active tasks | Within 500 retained total | 500 |
| Active + terminal tasks | 500 | 100,000 |
| Active per ordinary consumer | 100 | 100 |
| Active per federation importer | 1 | 1 |
| Retained pull IDs | 10,000 total | 100,000/principal; 2,000,000 total |
| Retained mutating POST records | 10,000 total | 100,000/principal; 2,000,000 total |
| HTTP requests per minute/principal | 240 | 240 |
| Concurrent broker connections | 32 | 32 |

The counts are separate per namespace. Records are retained through the exact 24-hour boundary according to broker time; expired records are removed on requests or the idle sweep. At the cap, new mutations/pulls are rejected (503), and new tasks rejected (429); valid existing replays are still available. No eviction of recent history to make room. These caps are policy choices, not validated throughput claims. Busy providers, many identities or disk exhaustion can still block admission. Maintain disk headroom and monitor counts. Expired rows free SQLite pages for reuse but do not necessarily shrink the database file. The active snapshot and single database writer remain scalability limits; do not assume arbitrary millions of concurrent jobs are supported.

## Upgrade and backup

1. Stop **all** old CXP processes. Back up the entire state directory (`~/.cxp-pre0` or your `--state` directory), including the database, keys, credentials and policy, to secure local storage. Do not copy a live SQLite database without using a consistent SQLite backup method. Avoid network, synced and shared filesystems.
2. Start the new broker with the original state directory and existing credentials. Migration runs inside one SQLite transaction. The old snapshot is split into active state, indexed replay records and terminal results. Existing policy must match. Any startup failure rolls back the migration.
3. Stop the new broker and run `python -m cxp storage-info --check` (with the same `--state`, before the subcommand, if applicable). Then rerun the demo, regression tests and an actual LAN computation.
4. **Database downgrade is unsupported.** Pre9 leaves a deliberately non-JSON marker in the old snapshot table so older brokers fail rather than opening an apparently empty market. Restore the complete pre-upgrade backup to downgrade; new work after migration will not be in that backup. Do not delete the marker or lock file to bypass safeguards.

`storage-info` is read-only and prints counts, file sizes and (optionally) SQLite `quick_check`, not credentials, results or task data. Use it when stopped for consistent file-size reporting and to avoid adding load to a busy broker. It does not initialize or migrate databases.

## Repeatable load test

From the release directory:

```
python tests/storage_load.py --polls 50000 --tasks 1000 --workers 4
```

This creates a temporary database and exercises direct broker calls from multiple threads with a simulated clock. It verifies old-poll replay and old-task retrieval after restart, the exact 24-hour boundary, expiry and database integrity. Successful task completions are synthetic integer results, not executed Wasm workloads. This isolates database behavior; it bypasses HTTPS, real rate limits, scheduling delay and actual day-long operation. Do not interpret the throughput as network or compute throughput. See the included `STORAGE-LOAD.json` for measured data.

## Remaining work

A fully indexed active-job database, larger and longer tests on real disks and networks, explicit disk budgets/backpressure, metrics/maintenance, backup recovery tests under actual power loss, high-availability designs, robust cross-broker settlement and comprehensive workload isolation are not delivered by this release. The security and deployment limitations of Draft 0/pre8 remain.
