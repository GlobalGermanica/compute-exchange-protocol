# pre4 — batch execution and measurement

Experimental extension `batch-metrics-v1`; Draft 0 core messages and execution profile unchanged. Only trusted private networks and mutually trusted workloads/providers. No public deployment.

## Consumer-side decomposition

`python -m cxp batch --workload primes --size 4000000 --chunks 8` counts primes in [0,size). `--workload pi-grid --size 20000` counts integer lattice points (x,y), 0 <= x,y < size, x*x+y*y <= size*size, and computes 4*count/size^2. The result is a discrete numerical approximation, not an exact value of pi. Add `--local` to execute sequentially without a broker. Default sizes: 2,000,000 primes or 10,000 grid; 8 chunks. Supported bounds: size 2..50,000,000 (primes), 2..20,000 (pi-grid), chunks 1..32 and <=size. Large sizes on slow devices may exceed the 8-second task watchdog; increase the chunk count or reduce size. A timeout is a failure, not a partial successful result.

`cxp.batch` builds deterministic restricted i32 Wasm modules (no imports, memory or host functions). The Python consumer divides and reduces the job; the protocol does not automatically parallelize arbitrary applications. Prime ranges are sized using a sqrt(n) trial-division cost heuristic (integral proportional to n^1.5); pi-grid divides rows evenly. Providers pull independent chunks as capacity becomes free. Faster providers can take more chunks, although polling delays, network conditions, contention and inaccurate estimates can distort balance. Pre4 batch itself has no automatic local-vs-remote routing or per-provider speed prediction. Pre6 adds a separate calibrated `allocate` command (ALLOCATION.md). Old Python and JavaScript providers can execute these modules without changing the existing wire profile. New batch consumer requires a pre4 broker for batched status retrieval. Existing single-job clients are unaffected.

## Optional batch status extension

`GET /cxp/draft0/batch/status?ids=UUID1,UUID2,...` uses the ordinary consumer bearer credential. 1..32 distinct lowercase canonical v4 UUIDs; each must belong to the authenticated consumer (otherwise 404, no partial response); malformed list 400; provider role 403. The ordered response is `{"extension":"batch-metrics-v1","tasks":[...]}`. Each row has the existing public task fields plus `metrics`: `queue_to_last_lease_ms`, `last_lease_to_terminal_ms`, `module_bytes`. Timestamp intervals use the broker wall clock; null if missing or reversed. These are elapsed intervals including queueing, retries or transport as applicable; not CPU seconds. `module_bytes` is raw Wasm size, not actual network traffic. New timestamps are persisted with the existing task data; older rows can lack timestamps. Reads are subject to existing caps and retention. Batch submission uses standard independent requests with per-task idempotency keys; it is not an atomic multi-task transaction. The batch helper attempts cancellation of known task IDs upon failure; a lost response may leave an unknown submitted task until TTL. Deadline is best effort around blocking I/O. There is no batch resume protocol. `--timeout` defaults to 120 seconds; maximum 300.

## Timing and CPU measurements

`python -m cxp benchmark --size 4000000 --chunks 8 --workers 2` executes the same chunks in three modes: direct sequential, direct parallel subprocesses, and a temporary loopback HTTPS broker with two provider threads launching isolated guest subprocesses. `--workers 1` is available. It checks every chunk against the local result. Timings include process startup and submission/polling where applicable, but exclude ephemeral broker setup. Measurements run in sequence, not randomized; repeat and compare medians for serious benchmarking. This is a one-host test, not a physical LAN throughput claim.

Python provider `--metrics` prints local per-task CPU and wall time in microseconds, measured inside Node via process.cpuUsage() and hrtime around validation, compilation, instantiation and execution. This excludes runtime startup and broker/network work, can include runtime/compiler activity, and is not a trusted attestation. Measurements are optional and not transmitted in core completion messages. Benchmark aggregates successful measurement samples; they are diagnostic only. Independent JavaScript provider remains interoperable but does not emit this optional telemetry. No actual energy, hard CPU quota, or full memory consumption measurement. Credits are unchanged (one accepted successful task = one unit), and must not be interpreted as measured work. Cooperative batches can exhaust available units and stop progressing; use ordinary mode for benchmarks. Federation remains one-hop and short-lease: the 8s task limit can be incompatible with downstream forwarding deadlines, so use direct ordinary broker/provider for these batches. Do not combine cooperative and federation modes.

## Two-device experiment

Use START-HERE.md to start a regular broker on Windows, pair the Windows consumer and Chromebook provider, and optionally pair a distinct Windows provider with the provider-b credential. On Chromebook use `python -m cxp provider --trusted-lab --metrics` instead of the JS command if you want local guest telemetry. On Windows consumer:

```
python -m cxp batch --workload primes --size 4000000 --chunks 8 --local
python -m cxp batch --workload primes --size 4000000 --chunks 8
```

Expected count: 283146 in both runs. Compare elapsed times, not just correctness. The first is sequential; `benchmark` supplies the fairer parallel-local reference on one host. Repeat, vary chunks and inspect the provider logs to see where each task ran. A slower remote run is a valid result. No internet exposure; existing lab security limitations remain.

## pre5 optimization

The Python consumer uses atomic batch-submit-v1 where supported and the body cap permits; it falls back to individual submission only on 404 or oversized batch. Python providers can wait briefly for work through pull-wait, with old-broker fallback. See PERFORMANCE-SECURITY.md.
