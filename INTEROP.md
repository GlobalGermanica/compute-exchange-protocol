# Cross-language interoperability

Both clients speak HTTPS/JSON Draft 0 to the Python broker. No alternate broker is supplied. Both use the same V8 Wasm engine but have separate module validators and wire clients. This tests language-level client interoperability, not independent organizational validation or full standards conformance.

## Provider: JavaScript instead of Python

On your Chromebook, follow START-HERE.md to install Node.js 22+ and securely create a `provider.json` configuration using `python -m cxp connect --role provider ...`. Then, instead of running the Python provider, use:

```sh
node independent/cxp.cjs provider ~/.cxp-pre0/provider.json --trusted-lab
```

Use the actual state path if you set `--state`. The Node provider performs outbound HTTPS requests; no Chromebook port forwarding is required. Stop with Ctrl+C; it stops requesting jobs and attempts to withdraw its offer after the current bounded operation. Do not run both providers with the same token. The broker provisions distinct provider-a and provider-b tokens for two concurrently running providers.

## JavaScript consumer (optional)

Create a consumer configuration as described in START-HERE.md. On Windows PowerShell:

```powershell
node independent/cxp.cjs capabilities "$HOME/.cxp-pre0/consumer.json"
node independent/cxp.cjs submit "$HOME/.cxp-pre0/consumer.json" examples/add.json
node independent/cxp.cjs wait "$HOME/.cxp-pre0/consumer.json" TASK_ID
```

Copy the returned task ID (not a token). Expected `SUCCEEDED`, result `42`. Other commands: `status`, `cancel`, `provider ... --trusted-lab --once`. `examples/multiply.json` is a distinct Wasm module returning 42 from 7 × 6.

The JS role config contains exactly the same `url`, `pin`, and `token` as the Python config. It can be provisioned without Python using a local editor, setting restrictive permissions (Linux chmod 600; Windows restrict ACLs). Verify the fingerprint through an independent trusted channel first; never bypass certificate pinning or share tokens in chat or command-line arguments. No npm dependencies. JavaScript response parsing assumes an honest broker and does not reject duplicate response keys. Neither CLI persists outgoing idempotency keys for crash-safe retry.
