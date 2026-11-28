# CXP pre7 — private gateway transport (experimental)

## Purpose and scope

Connect trusted CXP systems on different networks when only the gateway is reachable. Both the broker-side publisher and client-side access connector make outbound TLS 1.3 connections to a gateway. CXP's existing HTTPS, original broker certificate pin, role credentials, task and lease semantics remain unchanged. No new dependency beyond the existing Python/cryptography runtime. The gateway is a reference deployment adapter, **not a normative change to CXP Draft 0** or a new federation protocol.

```
consumer/provider/relay -> localhost access connector
                              | outbound TLS (gateway pin + access token)
                              v
                         private gateway
                              ^
                              | outbound TLS (gateway pin + publish token)
                        broker publisher -> localhost CXP broker
```

Inner CXP TLS passes end to end through the byte relay. The gateway terminates outer TLS, sees role tokens and traffic metadata, but does not normally see inner CXP request bodies or broker credentials. The original CXP broker pin must still be verified independently. No arbitrary target host or port may be requested; only the publisher's configured loopback broker is reachable. The access connector only listens on IPv4 loopback. One gateway instance maps to one broker; use separate instances and credentials for different brokers.

## Deployment restrictions

**Trusted lab only.** Use a private routed network or a pre-existing, access-controlled VPN spanning the Internet (e.g. your organization's private VPN). The CLI rejects wildcard and public bind addresses; bind the gateway only to its private VPN/LAN address, restrict inbound access to known peers with host/network firewalls, and do not forward home-router ports. Never expose the gateway or broker to arbitrary Internet clients. This release adds no NAT punching, VPN setup, public directory, multi-tenant routing, new workload sandbox, automatic certificate rotation, revocation UI or public-service DoS defense. The gateway is a point of availability and trust for connection routing, not a global CXP master. A gateway token grants access to the tunnel, not to the underlying CXP operations; all clients still need their own broker credentials. Authorized users can exhaust lanes or disrupt availability. Local users can access the loopback connector, but still need broker credentials. Trusted broker/providers can read or falsify work. Do not send sensitive data. Use a separate gateway state directory; do not share or sync state files. Verify pins and distribute tokens through a private, authenticated channel.

## Experimental gateway/1 wire behavior

- TLS 1.3 with manually verified SHA-256 leaf certificate pin. Connectors must verify the pin before sending a role token. The gateway uses separate random publish/access bearer tokens; no mutual TLS. First application frame is a newline-terminated JSON object `{"version":"cxp-gateway/1","role":"publish|access","token":"..."}` (role is one literal; maximum 512 bytes including newline). Never log or send tokens to a consumer of CXP jobs.
- Gateway matches a waiting publisher lane with an access connection. `OK\n` to each signals raw opaque byte forwarding in both directions. `DENIED\n`, `BUSY\n`, `UNAVAILABLE\n`, or a closed connection indicate failure. The publisher must remain silent while waiting. A closed or prematurely writing publisher is removed. An access connection is paired at most once. There is no session resumption or replay by the tunnel.
- Access waits about 1 s for a publisher; unassigned publishers expire after 20 s and reconnect. Default publisher preconnects 4 lanes, configurable 1–8. Gateway admits up to 32 handshake-completed connections and 12 waiting publisher lanes; access connector caps 8 active local clients. Auth and drain deadlines are 3 s, session lifetime 90 s, max bytes 16 MiB per direction. Admission happens after the TLS handshake; TLS floods and resource exhaustion are not comprehensively mitigated. Gateway and connectors close on EOF/error and do not support arbitrary TCP half-close or indefinite streams; designed for CXP's existing one-request-per-connection HTTP binding.
- On ordinary network failure, publishers reconnect (0.5 s backoff after errors), access connections fail and subsequent new requests can reconnect. Invalid role token or pin stops the affected connector rather than retrying. An access connector verifies the gateway when a local connection first arrives. The underlying broker's existing idempotency/lease semantics govern task recovery; a dropped tunnel does not guarantee a task was not executed. Query existing task IDs, do not blindly resubmit. Existing HTTP client timeout (4 s) and lease rules still constrain high-latency paths; WAN latency and packet loss are not measured here.
- The relay is transport-only; CXP federation still uses the separate `relay` command, one-hop directional exchange and its original scopes. Reconfigure the destination role URL to the local access connector while preserving the original destination broker pin. Cooperative accounting remains local to one broker.

## Test scope

`tests/test_gateway.py` exercises TLS role auth, wrong-pin no-data behavior, concurrent connections, idle disconnect cleanup, absent publisher, reconnect, malformed handshake, real WebAssembly workloads and broker-to-broker federation over the tunnel. `tests/gateway_smoke.py` starts five separate service processes. Both run over loopback, not a real WAN, NAT or physical devices. See `TEST-RESULTS.md`.
