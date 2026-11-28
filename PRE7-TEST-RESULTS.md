# CXP pre7 — verified test results

Test environment: Linux, Python 3.13.5, Node.js 22.16.0. All network integration tests use loopback, not physical machines or a WAN.

- Full final regression suite: **111 tests passed in 35.929 seconds**, no skips. See TEST-OUTPUT.txt. Includes 99 inherited pre6 tests and 12 new gateway tests.
- Five separate gateway service processes (broker, gateway, publisher, access connector, provider) and a consumer in the test process: **PASS**, result 42. See GATEWAY-SMOKE-OUTPUT.txt.
- Cross-broker federation over the new tunnel: **PASS**, result 42; covered in test_gateway.py.
- Standalone five-process federation smoke test: **PASS**, result 42, both usage counts 1. See FEDERATION-SMOKE-OUTPUT.txt.
- Reciprocal exchange demo: **PASS**, 16 units conserved. See COOPERATIVE-DEMO-OUTPUT.txt.
- Gateway tests also validate rejection of wrong role tokens, no application bytes sent on a gateway pin mismatch, inner CXP pin/token checks, private-only bind addresses, concurrent access, absent publishers, idle lane removal, malformed requests, and reconnect after connection loss.

Earlier in development a shutdown-order issue on Python 3.13 caused a test to stall; closing listeners before cancelling handlers and awaiting closure resolved it. Intermediate test runs also observed a transient connection-reset diagnostic during test teardown; the final 111-test log contains no such diagnostic. The release is not a security audit. No Windows pre7, physical LAN, private VPN, Internet latency, NAT or long-duration stress testing has been performed. Public exposure and untrusted code remain prohibited. The adapter adds no workload isolation, no global discovery, no cross-broker credit settlement and no full conformance claim. Earlier allocation benchmarks and test outputs are historical (see PRE6-TEST-RESULTS.md).
