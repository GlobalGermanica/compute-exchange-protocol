# CXP pre9 — verified test results

Tested in Linux x86-64, Python 3.13.5, Node.js 22.16.0, SQLite 3.46.1. Results below are local laboratory results only. The physical Windows/Chromebook LAN, actual WAN, production isolation and independent broker conformance remain unverified.

| Test | Result |
|---|---|
| `python -m unittest discover -s tests -v` | 142/142 passed, no skips; 46.718 s |
| `python tests/process_smoke.py` | PASS, separate broker/provider/consumer processes |
| `python tests/federation_smoke.py` | PASS, two brokers and relay, result 42 |
| `python tests/gateway_smoke.py` | PASS, five separate service processes, result 42 |
| `python -m cxp cooperative-demo` | PASS, all 16 units conserved |
| `python tests/storage_load.py --polls 50000 --tasks 1000 --workers 4` | PASS, simulated storage load |

The 16 added tests include old-schema migration and rollback, retained results, replay limits, process-kill recovery, injected transaction failure (including cooperative settlement), clock rollback, storage inspection, strict Linux process-creation restrictions and cancelled gateway close. Existing tests that inspected the old private JSON snapshot were updated to query the new storage schema; protocol assertions remain intact. No resource warnings were reported by the final suite. This is not a guarantee of leak-free operation.

## Storage load (actual measured local results)

| Metric | Measurement |
|---|---:|
| Idle pulls | 50,000 |
| Synthetic complete task lifecycles | 1,000 |
| Concurrent polling threads | 4 |
| First 25,000 idle pulls | 18.5105 s; 1,350.6 pulls/s |
| Last 25,000 idle pulls | 20.0482 s; 1,247.0 pulls/s |
| Synthetic task lifecycle phase | 3.1187 s |
| Reopen database | 0.0181 s |
| Expiry purge | 0.5302 s |
| Retained pull records including task and probe pulls | 51,001 |
| Retained mutation records | 2,001 |
| Retained terminal results | 1,000 |
| Database / WAL before expiry | 11,513,856 / 4,190,072 bytes |
| Replay and old task retrieval after restart | PASS |
| Exact simulated 24h boundary and later purge | PASS |
| SQLite integrity check after purge | ok |

The load test calls the broker's storage/state logic directly using a frozen, then advanced, simulated clock. It does not execute Wasm for the synthetic task phase, measure network throughput, exercise HTTP rate limits, test power loss, or establish that a broker can run for a real 24 hours. Limits at 100,000 retained tasks or 2,000,000 replay records per namespace were not stress tested. The actual HTTPS/Wasm tests are separately reported above. Raw results are in `STORAGE-LOAD.json`, `TEST-OUTPUT.txt` and the smoke-test logs. Historical benchmark and previous test reports are retained as such.

See `RELEASE-READINESS.md` and `STORAGE.md` for remaining risks and the required offline backup before a one-way database migration.
