# pre6 — calibrated compute allocation

Experimental `allocation-v1` extension. This is a conservative consumer-side policy for the two existing batch SDK workloads, not a normative Draft 0 scheduler or a universal performance predictor. Trusted lab only. No untrusted code or public Internet deployment.

## Commands

`python -m cxp allocation-demo` starts a temporary local broker and two provider threads, calibrates two workload sizes (three repetitions each), chooses a route for 2,000,000 integers, executes both forced routes for comparison and verifies the counts. It does not alter your usual state directory. Each actual computation uses isolated guest subprocesses. No physical network is involved in this demo.

For a real LAN: follow START-HERE.md to start a regular broker, pair a consumer and pair one or more distinct providers. Node.js 22+ is required on the consumer as well as providers for calibration/local execution. Keep the broker and providers running, and do not forward Internet ports.

On the consumer:

```
python -m cxp calibrate --workload primes --small 500000 --large 4000000 --chunks 8 --workers 2 --repeats 3
python -m cxp allocate --workload primes --size 2000000 --chunks 8 --workers 2
```

Calibration **really executes jobs** locally and through the configured ordinary broker. It is not a passive benchmark or a free capacity query. Only do it on a pool you are authorized to use. It requires compatible idle providers, compares each chunk result, alternates local-first/broker-first within each sample size, records raw elapsed times, and refuses to save a new model if provider configuration changes or results disagree. Choose `--workers` to match a reasonable direct local parallel baseline (1, 2, 4 or 8); keep it the same for calibration and allocation. For a slower host use smaller sizes, or a suitable number of chunks. Every chunk must finish within existing Wasm watchdog limits. `--repeats` is 2–5. Default sizes for pi-grid are 2000 and 20000; default allocated size is 10000. `--timeout` (1–300 s) is a best-effort per-remote-batch deadline, not a deadline for the entire calibration or local run. `--model PATH` overrides the per-workload model in the CXP state directory. Models contain no credentials or raw provider names; local file storage is not attested.

Force either route if desired:

```
python -m cxp allocate --size 2000000 --chunks 8 --workers 2 --route local
python -m cxp allocate --size 2000000 --chunks 8 --workers 2 --route broker
```

A forced broker route is the same known workload submission as `batch` and can use configured cooperative credits; it bypasses the prediction and idle checks. Automatic mode and calibration deliberately do not spend cooperative credits. A forced local route does not need broker credentials. All routes require the appropriate software on the executing host. Report fields include `allocation.route`, `allocation.reason`, predicted timings when available, measured `elapsed_s`, `decision_s`, and `total_elapsed_s` (including routing decision). A remote failure after submission is not silently retried locally; use existing task IDs, status/cancellation and lease expiry to resolve ambiguous completion.

## Selection model

1. Query broker capacity over pinned authenticated HTTPS. No valid model/configuration: use local without querying. Ordinary connectivity or unsupported-extension failure: select local before submission. Authentication/authorization and TLS pin failures: surface error, not silent fallback.
2. Require an idle regular broker with compatible slots and no eligible relay slots. The model must match the consumer host/runtime fingerprint, broker address+certificate pin, workload, chunk count, worker count and current capacity identifier/slot count. Age must be at most 24 hours; future timestamps, invalid samples and out-of-range sizes are rejected. Broker restart changes the capacity identifier and requires new calibration. Recalibrate when hardware, network, runtime settings or usage patterns change, even if the configuration identifier does not change.
3. Interpolate between two measured sizes in workload-specific work coordinates: size^1.5 for trial-division prime counting, size^2 for the grid. These are heuristic costs, not CPU measurements. Use the fastest measured local time and slowest measured broker time at each endpoint, not an optimistic remote mean.
4. Add a conservative latency surcharge to the broker estimate: max(0, current HTTPS probe time − calibration median probe time) × (3 × chunks + 2). This is an empirical heuristic, not a count of actual sequential network round trips. Select broker only when estimated broker time is at most 80% of estimated local time; otherwise local. No extrapolation or automatic hybrid scheduling. The probe and host-runtime check add decision overhead. No guarantee that the chosen route will be faster.

Capacity is advisory, not reserved. Load and provider membership can change between the probe and execution; endpoint checks before/after calibration samples cannot detect every transient change. Different machines with identical credentials/offer properties may look identical. Measurements depend on actual provider speeds, competing work, security settings and OS scheduling. The current model handles only tiny input/output payloads in the two known workloads, not arbitrary data transfer, energy, GPU or per-worker scheduling. `--workers` is local parallelism only; the broker decides actual distribution. Calibration creates normal tasks subject to broker admission/replay limits and retention; excessive calibration can exhaust these limits. Use a fresh lab state if required. No claim of optimal allocation.

## Wire contract (optional extension)

`GET /cxp/draft0/allocation/capacity` uses a normal consumer credential. Provider, relay and federation roles receive 403; old brokers may return 404. The response is:

```
{"extension":"allocation-v1","profile":"wasm-i32-v1","slots":2,"free_slots":2,"relay_slots":0,"queued":0,"leased":0,"cooperative":false,"capacity_id":"64 lowercase hex characters"}
```

`slots` and `free_slots` count compatible direct provider slots (memory >= 1 MiB, max_wall_ms >= 8000, existing execution profile). Free slots subtract active leases per provider. `relay_slots` counts compatible advertised relay slots (not necessarily free). `queued` and `leased` count all current queued tasks and active leases, not just those owned by the requesting consumer; this exposes coarse pool activity to authorized members, so use only a trusted pool. `cooperative` indicates local broker policy. `capacity_id` is an opaque, broker-process-scoped HMAC of sorted compatible direct provider credential identities and offers, with a random ephemeral key. No raw identities or secrets are sent. It changes on broker restart or compatible provider configuration change; it is not a reservation, identity proof, hardware attestation or unique measurement epoch. Expired offers/leases are cleaned by the existing market logic. The Draft 0 core is unchanged. The new Python client works with old brokers through conservative local fallback; old providers need no changes. JavaScript roles do not implement auto allocation in pre6.
