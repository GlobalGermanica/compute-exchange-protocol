# pre5 test results

Tested in the local Linux x86_64 build environment with Python 3.13.5, Node 22.16.0, libseccomp and prlimit. **80/80 automated tests passed**, no skips, in 25.847 s (`TEST-OUTPUT.txt`). The 68 inherited tests and 12 new tests include batch atomicity, changed-payload replay rejection, admission limits, restart recovery, network syscall denial after exec, strict guarded Wasm and provider execution, duplicate HTTP headers, bounded waiting, shared pull replay and admission fallback. Tests exercise trusted-lab behaviors, not security against arbitrary malicious runtime code.

During pre5 development, the independent-process smoke, five-process federation smoke and cooperative exchange demo passed; their output is included. These ran before the final addition of the long-poll admission cap; the final automated suite covers that cap. All computation uses the existing restricted i32 Wasm profile. No physical Windows or Chromebook test was performed for pre5. No full Draft 0 conformance, energy savings, public-readiness or independent security audit claim.

## Performance comparison

Two runs per version per workload, alternating pre4/pre5 and pre5/pre4, on the same host over loopback HTTPS with two providers and eight chunks. No concurrent benchmark runs. New optional strict Linux guard disabled for comparability; previous runtime protections still active. The median of two values is their midpoint. All eight runs returned matching chunk results.

| Workload | pre4 broker | pre5 broker | pre5 direct parallel | Broker time reduction |
|---|---:|---:|---:|---:|
| primes | 1.3203 s | 1.0874 s | 0.8671 s | 17.6% |
| pi-grid | 1.5705 s | 0.9094 s | 0.5805 s | 42.1% |

These small-sample measurements are illustrative, not statistically conclusive. Direct parallel local execution remained faster. Primes: 283146; pi-grid: 314179213 lattice points (pi estimate 3.14179213). Raw results in BENCHMARK-COMPARISON.json; reproduce with `python tests/compare_pre4.py PATH_TO_PRE4 --repetitions 3`. No measured speedup across physical devices or energy claim.
