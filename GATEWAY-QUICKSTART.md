# CXP pre7 — gateway quickstart

Run from the extracted `cxp-v0.1` directory. Python 3.10+ and cryptography, plus maintained Node.js 22+ on providers. On Debian activate a virtual environment before installing dependencies. Real cross-network deployment is unverified. For the first trial use loopback only.

```powershell
python -m pip install -r requirements.txt
python tests/gateway_smoke.py
python -m unittest discover -s tests -v
```

The smoke test creates disposable credentials and verifies a full computation through five separate service processes. Expected value: 42. For real deployment, keep every machine and workload trusted; use a private VPN or routed private network between hosts. Do not open the gateway/broker to the public Internet. See GATEWAY.md before proceeding. No VPN software is installed or configured by CXP. On a private VPN only the gateway needs to be reachable by the publisher and access client. Both broker and client can be behind NAT with no inbound port forwarding, provided the VPN routes work. On a single LAN you can use the existing direct CXP setup instead.

## 1. Gateway host

In a terminal on a trusted gateway host, use a fresh state directory:

```powershell
python -m cxp gateway-init
python -m cxp gateway --bind 127.0.0.1 --port 8443 --trusted-lab
```

For remote private peers, replace 127.0.0.1 with the gateway's verified private VPN IP and firewall-allow TCP 8443 only from approved peers. Do not use a public IP or 0.0.0.0. The default gateway state is `~/.cxp-gateway-pre7`; `gateway-info` displays the pin and both secret role tokens if needed. Keep the gateway pin (GATEWAY_PIN), publish token and access token private except for their authorized recipients. The pin itself is not a secret, but must be transmitted authentically. Keep this terminal open.

## 2. Broker host (e.g. Windows)

Use a separate fresh broker state, to avoid touching earlier experiments:

```powershell
python -m cxp --state "$env:LOCALAPPDATA\cxp-pre7-lab" init
python -m cxp --state "$env:LOCALAPPDATA\cxp-pre7-lab" broker --bind 127.0.0.1 --port 8400 --trusted-lab
```

Record the BROKER_PIN and separate broker consumer/provider tokens. This broker must remain loopback-only. In another terminal, launch the outbound publisher:

```powershell
python -m cxp tunnel --role publish --gateway GATEWAY_PRIVATE_IP --port 8443 --pin GATEWAY_PIN --local-port 8400 --trusted-lab
```

Enter the gateway **publish** token at the hidden prompt. Replace uppercase placeholders with verified values. Leave running. For a one-host trial, GATEWAY_PRIVATE_IP is 127.0.0.1.

## 3. Client host (e.g. Chromebook)

On Debian, extract the package in Linux files and install Python dependencies in a virtual environment:

```bash
cd ~/cxp-v0.1
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m cxp tunnel --role access --gateway GATEWAY_PRIVATE_IP --port 8443 --pin GATEWAY_PIN --local-port 8401 --trusted-lab
```

Enter the gateway **access** token. Keep this terminal open. The connector listens only on 127.0.0.1:8401. In a second Debian terminal, inside the package and with the venv active:

```bash
python -m cxp --state ~/.cxp-pre7-remote connect --role provider --url https://127.0.0.1:8401 --pin BROKER_PIN
python -m cxp --state ~/.cxp-pre7-remote provider --trusted-lab
```

Use the original **broker provider** token and **broker** certificate pin, not the gateway credentials. To enable the existing optional Linux guard, add `--strict-linux` to the provider command if the host supports it. A maintained Node.js 22+ is required on the Chromebook. Stop if pairing fails, verify addresses and both pins; never disable pin verification. Another access connector on a separate approved host can use the same gateway access token for a consumer, but must have its own authorized CXP credential. Access listeners always stay loopback-only. No consumer config is needed on the Chromebook for the following Windows submission.

## 4. Submit from the broker host

In a third Windows terminal:

```powershell
python -m cxp --state "$env:LOCALAPPDATA\cxp-pre7-consumer" connect --role consumer --url https://127.0.0.1:8400 --pin BROKER_PIN
python -m cxp --state "$env:LOCALAPPDATA\cxp-pre7-consumer" submit --a 19 --b 23
python -m cxp --state "$env:LOCALAPPDATA\cxp-pre7-consumer" wait TASK_ID
```

Use the original broker consumer token. Replace TASK_ID with the returned UUID. Expected result 42. The Chromebook should log the same task ID. This is a true physical two-device test only if running on separate devices; the supplied automated smoke test is not.

## Federation

For two independent broker networks, publish Broker B through the gateway as above. On the A relay host run an access connector on 8401. Follow `FEDERATION-QUICKSTART.md` for scoped federation credentials, but configure the relay's destination (`--role federation`) as `https://127.0.0.1:8401` with **Broker B's** pin and federation token. Keep the source pointing to Broker A. Use separate state directories and non-conflicting local ports. Start the regular `relay --trusted-lab`. Federation stays one-hop and directional. Do not combine with cooperative policy yet.

## Shutdown and troubleshooting

Ctrl+C stops services. If the gateway is unavailable, publishers retry; restart it with the same state/pin. If access fails before the publisher starts, start publisher and broker and retry after lanes reconnect. Check firewall/VPN routing privately, not by opening public ports. If the broker certificate or gateway certificate changes, verify the new pin independently and re-pair; never bypass pin verification. Interrupted tasks may have executed; recover status by ID and respect existing idempotency/lease rules. The CXP client has a 4 s HTTP timeout; do not assume long-distance connections will be reliable. Never run this unattended or accept untrusted workloads.
