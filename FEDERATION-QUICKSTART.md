# CXP pre2 — two independently operated brokers

**Private trusted lab only.** No internet exposure, router port forwarding or untrusted code. Requires Python 3.10+ and cryptography, and maintained Node.js 22+ on providers. Run from the extracted `cxp-v0.1` directory. The following self-contained demonstration creates disposable state:

```powershell
python -m pip install -r requirements.txt
python -m cxp federation-demo
python tests/federation_smoke.py
```

Expected final result: 42, with one successful task on both brokers. `federation_smoke.py` uses separate OS processes, not two physical machines.

## Windows + Chromebook: two brokers on Windows, provider on Chromebook

This topology gives each broker its own certificate and database, while keeping all inbound listening on Windows (ChromeOS Debian only needs outbound connections). The two brokers are independent logical networks, not physically isolated LANs. To deploy on separate physical broker hosts, use reachable private addresses and the same credential/pin setup. Replace placeholders, don't type them literally. Never paste tokens into chat. Stop old CXP processes first.

Windows PowerShell, from `cxp-v0.1`:

```powershell
python -m cxp --state "$env:LOCALAPPDATA\cxp-lab-a" init
python -m cxp --state "$env:LOCALAPPDATA\cxp-lab-b" init
python -m cxp --state "$env:LOCALAPPDATA\cxp-lab-a" grant-federation --role relay --name a-to-b
python -m cxp --state "$env:LOCALAPPDATA\cxp-lab-b" grant-federation --role federation --name from-a
```

These are fresh lab identities so your pre1 default state remains unchanged. Record the A and B pins and respective tokens privately. Run `info` for each state if necessary. These commands store credentials under your local application-data directory instead of the synchronized project folder. Grant before starting brokers.

Terminal 1 (A):

```powershell
python -m cxp --state "$env:LOCALAPPDATA\cxp-lab-a" broker --port 8400 --trusted-lab
```

Terminal 2 (B): replace the example IP with your actual Windows private IPv4 address in every B command below.

```powershell
python -m cxp --state "$env:LOCALAPPDATA\cxp-lab-b" broker --bind 192.168.1.20 --port 8401 --trusted-lab
```

Only allow port 8401 from your trusted private subnet in Windows Firewall. Check `ipconfig`; replace the example address with the actual private IPv4 address. No public firewall or router rule.

Terminal 3 (relay):

```powershell
python -m cxp --state "$env:LOCALAPPDATA\cxp-lab-relay" connect --role relay --url https://127.0.0.1:8400 --pin A_PIN
python -m cxp --state "$env:LOCALAPPDATA\cxp-lab-relay" connect --role federation --url https://192.168.1.20:8401 --pin B_PIN
python -m cxp --state "$env:LOCALAPPDATA\cxp-lab-relay" relay --trusted-lab
```

First prompt: A's `a-to-b` token. Second prompt: B's `from-a` token. Keep the relay running. It will only claim source work when B advertises spare ordinary provider capacity.

Chromebook Debian terminal, with CXP pre2 extracted in Linux files and a working Node 22+ installation:

```bash
cd ~/cxp-v0.1
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m cxp --state ~/.cxp-lab-b-provider connect --role provider --url https://192.168.1.20:8401 --pin B_PIN
python -m cxp --state ~/.cxp-lab-b-provider provider --trusted-lab
```

Enter B's `provider-a` token. Use actual IP and verified B pin. Leave running. No provider should be attached to A for this test.

Windows terminal 4 (consumer):

```powershell
python -m cxp --state "$env:LOCALAPPDATA\cxp-lab-consumer" connect --role consumer --url https://127.0.0.1:8400 --pin A_PIN
python -m cxp --state "$env:LOCALAPPDATA\cxp-lab-consumer" submit --a 19 --b 23
python -m cxp --state "$env:LOCALAPPDATA\cxp-lab-consumer" wait TASK_ID
python -m cxp --state "$env:LOCALAPPDATA\cxp-lab-relay" federation-usage
```

Use A's consumer token, then replace TASK_ID with the returned UUID. Expected SUCCEEDED with value 42. The relay prints the source and destination task IDs; the Chromebook prints the destination task ID. Both brokers should report one success if this is a fresh lab. For a second run, submit another job; do not reconnect unless the config needs changing. Existing `connect` refuses to overwrite a config; remove only that role's private JSON file and re-pair if needed.

Stop the provider, relay and brokers using Ctrl+C when finished. Do not keep them running unattended. See FEDERATION.md for protocol details and caveats.
