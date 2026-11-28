# CXP pre9.1 — Windows test portability patch

A user-reported Windows/Python 3.13 pre9 test run completed the three Draft 0 demo vectors and ran 142 tests: 135 passed, one failed, one errored, five Linux-only tests skipped.

- `tests/test_pre8.py`: normalize subprocess readiness line endings before comparison. The cross-process lock exclusion and post-crash reopening assertions remain unchanged.
- `tests/test_pre9.py`: use `contextlib.closing` for both SQLite fixture connections. The SQLite connection context manager commits or rolls back but does not close the file. The fixture creation transaction remains explicit; migration, rollback, replay, and restart assertions are unchanged.

The runtime, dependencies, storage format, and wire protocol are unchanged from pre9. No broker migration is needed for this patch alone. Existing pre9 release reports and benchmark results are historical; they are not new pre9.1 measurements.

## Patch verification

Linux x86-64, Python 3.13.5, Node.js 22.16.0: 142/142 tests passed, no skips, 45.390 seconds. See `WINDOWS-PATCH-TEST-OUTPUT.txt`. Both affected test modules also passed separately (31 tests).

Windows validation of the patch remains pending. Expected result on the same Windows machine: 137 passed, five Linux-only skips, no failures or errors. Run `python -m unittest discover -s tests -v` from the extracted directory.

Trusted private lab only. No public internet deployment or untrusted workload execution.
