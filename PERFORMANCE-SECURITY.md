# pre5 — performance and security extensions

**Trusted lab only. Not a complete sandbox or a public deployment release.** Draft 0 remains unchanged; these are optional experimental extensions. Existing single-task clients, including the independent JavaScript provider, still use the original wire contract. The Python provider falls back on HTTP 404 to ordinary pull; the Python batch consumer falls back on HTTP 404 to individual submissions (also if the batch exceeds the body cap). Other failures are not interpreted as lack of support.

## Atomic batch submission (`batch-submit-v1`)

`POST /cxp/draft0/batch/submit` with normal consumer credentials and UUIDv4 `Idempotency-Key`. JSON body `{"tasks":[<Draft 0 task>,...]}` (1–32 entries, total encoded body at most 131072 bytes). HTTP 201 response `{"extension":"batch-submit-v1","tasks":[<public task record>,...]}` in request order. All tasks must validate and fit admission limits, or no tasks are inserted. The broker commits the tasks and the replay record in the same transaction. The exact same key and bytes return the original task IDs; changed bytes return 409. Federation imports may not use this endpoint. Cooperative mode still charges per successfully completed task, not per batch. If a submission response is lost, the SDK retries once with identical bytes and key, but it does not persist that key across consumer crashes. No silent fallback after ambiguous failures; unknown remote task IDs may require operator recovery. Status polling is 350 ms; broker retains its rate cap.

## Bounded provider waiting (`pull-wait`, experimental)

`POST /cxp/draft0/providers/pull-wait` with normal provider credential and existing `{"pull_id":"<uuid>"}`. For old broker compatibility clients also send an idempotency header; the new endpoint uses the same provider + pull-ID replay namespace as ordinary pull and ignores that extra header. On eligible queued work (or a previous pull ID), proceeds immediately; otherwise waits up to 1.5 seconds for a change before trying the same atomic pull operation. Response is the existing lease or 204, or the same errors. It may return early on unavailable offers or potentially eligible but policy-blocked work. The server caps simultaneous waiting requests at eight of 32 connection slots; additional requests immediately use ordinary pull. The provider includes wait time in its conservative lease deadline calculation. It backs off 1.1 s after short empty responses and 0.1 s after empty responses that already waited >=1 s. The original JavaScript provider and relay continue to use normal pull. Waiting does not allocate or reserve work until the final atomic pull. This is not a scalable push/event service; the broker still has small replay, task and rate limits.

## Linux guest guard

Optional Python provider flag `--strict-linux` requires Linux, `/usr/bin/prlimit`, Python, a maintained Node.js 22+ and `libseccomp.so.2` (Debian package `libseccomp2`). It fails at startup if the guard probe fails; if installing the filter for a task fails, the task returns provider failure, never falls back to unrestricted execution. In addition to existing runtime permissions, watchdog and prlimit, the launcher sets `no_new_privs` and applies an inherited seccomp filter denying socket creation and selected network/privilege-sensitive system calls. The restriction persists through exec into Node and its threads; a test directly checks AF_INET, AF_INET6 and AF_UNIX socket denial after exec. The launcher gets a sanitized environment and no inherited application sockets. This is a denylist, not a complete syscall allowlist. It does not isolate filesystem access at the kernel level, provide an exclusive OS identity, enforce aggregate CPU budgets, guarantee child cleanup after abrupt parent death, or protect against every runtime/kernel flaw. The independent JS provider does not use this new guard. Windows has no equivalent guard; `--strict-linux` refuses to start there.

On Chromebook Debian, after pairing according to START-HERE.md:

```
sudo apt install libseccomp2 util-linux
python -m cxp provider --trusted-lab --strict-linux --metrics
```

This works without additional internet access once dependencies are installed. Tested on Linux x86_64 in the build environment, not yet on physical ChromeOS. No guarantee for other architectures.

## HTTP boundary hardening

Reject duplicate Authorization, Idempotency-Key, Content-Type, Content-Length, Transfer-Encoding and Content-Encoding headers, including duplicate GET lengths. Reject any presence of Transfer-Encoding or Content-Encoding, including empty values. This is defense in depth, not a complete audit of HTTP parsing or denial-of-service resilience.

## Next gates

Full OS isolation on Windows and Linux (including filesystem and process controls), independent review, stronger provider trust/result verification, robust persistent outgoing request tracking, longer-running broker scale tests, genuine LAN comparison, and independent broker implementation. Do not expose this service to the public internet. The protocol is still experimental.
