# CXP pre8 — verified test results

Test environment: Linux, Python 3.13.5, Node.js 22.16.0. All network integration tests use loopback; no physical LAN or WAN test.

- Final automated suite: **126 tests passed in 39.954 seconds**, no skips or failures. See TEST-OUTPUT.txt (includes all 111 inherited tests and 15 new release-hardening tests).
- Separate broker/provider/consumer processes: PASS, result 42.
- Five-process federation smoke test: PASS, result 42, both usage counts 1.
- Five-service-process gateway smoke test: PASS, result 42; consumer in smoke-test process.
- Cooperative exchange demo: PASS, all 16 units conserved.
- Demo arithmetic vectors: PASS, 42, 0, and -2147483648.

New tests cover local and cross-process exclusive ownership, lock release after process death or failed initialization, idempotent close, persistent idle lease retry and expiry, clock rollback, replay retention, credential validation, explicit private binding, slow HTTP trickle deadline, incomplete body rejection, idle service-loop sweep, and Linux signal denial with real Wasm execution.

The first 126-test run had one error: the pre3 cooperative-policy-change test attempted a second simultaneous database open, now prohibited by the pre8 lock. The test was corrected to close/reopen the market while still asserting rejection of changed policy and checking invariants. The full rerun passed. The final test output contains a TLS connection reset diagnostic and resource warnings for gateway teardown; tests passed, but gateway cleanup reliability requires further investigation. The smoke tests were then rerun successfully. This is not a security audit or an endurance benchmark.

Windows pre8, physical offline LAN interoperability, public WAN connectivity, production isolation, and independent broker conformance remain unverified. Historical benchmark data and pre7 logs are included as such. See RELEASE-READINESS.md for release blockers and trusted-lab restrictions.
