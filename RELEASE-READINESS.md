# CXP v0.1 release readiness

**Status: trusted-laboratory prototype only.** Publishing an experimental specification and source for technical review is different from exposing a public compute network. Draft 0 remains an experimental proposal, not an adopted standard.

| Risk | pre9 mitigation | Remaining risk |
|---|---|---|
| Idle polls exhaust small global replay map | Indexed per-principal/global records, 24-hour retention | Finite quotas and disk; heavy/busy identities can still hit caps |
| Completed jobs block admission at 500 | Separate indexed terminal archive; 100,000 total cap | Active snapshot is bounded but still serialized; no disk quota or HA |
| Upgrade loses result/credit/replay | Atomic migration, single writer, rollback, old-format marker | Must back up stopped DB; old binaries do not all honor locks; no database downgrade |
| Clock rollback shortens new replay retention | Persisted high-water mark for new retention timestamps | Forward jumps and power/disk failure still require testing |
| Gateway teardown leaks | Track through close and abort cancelled/timed-out transports | Real WAN, repeated process crashes, prolonged stress and other platforms unverified |
| Guest creates child processes | Optional Linux seccomp deny fork/vfork/non-thread clone | No production filesystem or full process isolation; Windows/JS lack equivalent guard |

## Public-network gates

| Gate | State |
|---|---|
| Regression suite and lab smoke tests | See V0.1-VALIDATION.md for current evidence and TEST-RESULTS.md for historical pre9 results |
| Database migration, bounded retention and rollback | Automated tests and synthetic load; see STORAGE.md |
| Continuous unattended operation | Not validated; no actual day-long network or disk-pressure test |
| Physical Windows/Debian and offline LAN | Pending for v0.1 |
| Independent networks over a private VPN | Loopback simulation only; field test pending |
| Independent broker implementation | Missing; Python and JS are client/provider implementations, both V8-based |
| Draft 0 conformance | Partial; full memory/profile and C16/C17/C23/C24 evidence missing |
| OS-enforced isolation | Missing production sandbox on Windows and Linux; no untrusted work |
| Credential lifecycle, revocation and abuse controls | Incomplete |
| Result verification and economic accounting | Trusted providers only; one accepted task = one unit; no cross-broker credit settlement |
| WAN performance and resource fairness | No proven physical speedup, energy improvement or global fairness |
| Independent security review | Missing |

## Operator procedure

Stop all old brokers, make a private offline backup, use a local unsynchronized filesystem, and follow STORAGE.md for the one-way migration. Run `storage-info --check` and the complete tests on both target platforms. A skipped or failed isolation check is unverified, not passed. Bind only to explicit loopback or allowed private addresses; restrict the firewall to trusted peers. No port forwarding, no public listeners, no untrusted code or sensitive inputs. Prefer a low-privilege test account/disposable VM. On supported Debian, use the Python provider with `--strict-linux` if its startup probe succeeds; this is not a full sandbox. Stop all processes when finished. Do not operate unattended or publicly.

This v0.1 package is intended for technical review, not an open compute service. Continue engineering isolation and long-duration reliability, independently implement the broker, and test actual LAN/WAN behavior. No release label by itself satisfies the gates above.
