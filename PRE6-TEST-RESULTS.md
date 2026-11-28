# pre6 test results

Tested in the local Linux x86_64 build environment with Python 3.13.5, Node 22.16.0, libseccomp and prlimit. **99/99 tests passed, no skips, in 29.603 s** (`TEST-OUTPUT.txt`). The 80 inherited tests and 19 new tests exercise capacity scope, compatible offers and leases, offer expiry, restart invalidation, calibration, conservative route prediction, stale models, credit safety, authentication failure, malformed inputs and no silent retry after a remote failure. A real pinned-HTTPS test with one provider calibrates and executes a known workload; synthetic timing tests cover a predicted remote advantage, insufficient advantage and increased latency. No real speedup is implied by synthetic measurements.

The independent-process smoke, five-process federation smoke and cooperative exchange demo passed on pre6; captured outputs included. No physical Windows or Chromebook test was performed for pre6.

## Allocation demo

Actual single-host loopback HTTPS experiment, two provider threads, isolated guest subprocesses, eight chunks, two local baseline workers. Three alternating-order samples at each calibration size (500,000 and 4,000,000 integers), then one execution each in automatic, forced local and forced broker modes at 2,000,000 integers. All three returned the independently known count 148,933; calibration also checked every remote chunk against local execution.

| Route | Estimated elapsed | Measured elapsed |
|---|---:|---:|
| Local | 0.5227 s | 0.5997 s (forced) |
| Broker | 0.9677 s | 0.7443 s (forced) |
| Auto (selected local) | — | 0.4902 s, 0.5010 s including decision |

Decision cost 0.0108 s. The prediction correctly preferred local on this run. Different runs of the local workload vary; the faster automatic run versus the forced local run is not evidence that the scheduler accelerates local execution. These are one-run validation results, not a statistically conclusive comparison or proof of a physical network speedup. See ALLOCATION-DEMO.json for the raw measurements. Pre5 comparisons are historical, in PRE5-TEST-RESULTS.md and BENCHMARK-COMPARISON.json.

Trusted-lab only. Full isolation, public networking, verified accounting, independent broker implementations, real multi-host throughput and optimality are not established.
