# CXP pre3: Windows + Chromebook cooperative experiment

Use trusted devices and a trusted private network only. Do not port-forward to the internet. Install Python 3.10+, Node.js 22+ on providers and `cryptography` via `python -m pip install -r requirements.txt` (use a Python virtual environment on Debian). Run commands inside the extracted cxp-v0.1 folder. On Debian activate the venv in every terminal. `python -m cxp cooperative-demo` first runs a complete two-member loopback demonstration; no existing credentials needed.

## 1. Windows: create and run an independent cooperative broker

Stop any old broker using port 8400. Check ipconfig first; replace 192.168.1.20 everywhere below with the actual Windows private IPv4 address. Use a new local state directory outside synced folders, e.g.:

```powershell
python -m cxp --state "$env:LOCALAPPDATA/cxp-coop-broker" coop-init
python -m cxp --state "$env:LOCALAPPDATA/cxp-coop-broker" broker --bind 192.168.1.20 --port 8400 --trusted-lab
```

Record the displayed SHA256 certificate pin and four role tokens privately. Use `ipconfig` to find the current Windows Wi-Fi IPv4 address. Allow inbound TCP 8400 only on the trusted private network if the firewall asks. Do not use the example IP without checking it.

## 2. Windows: member A consumer and provider

In another PowerShell terminal, configure separate client state. Replace `PIN` with the actual certificate pin. Use the `consumer` token for the first command and the `provider-a` token for the second.

```powershell
python -m cxp --state "$env:LOCALAPPDATA/cxp-member-a" connect --role consumer --url https://192.168.1.20:8400 --pin PIN
python -m cxp --state "$env:LOCALAPPDATA/cxp-member-a" connect --role provider --url https://192.168.1.20:8400 --pin PIN
python -m cxp --state "$env:LOCALAPPDATA/cxp-member-a" provider --trusted-lab
```

## 3. Chromebook: member B consumer and provider

In Debian terminal, replace `192.168.1.20` with the current Windows address, `PIN` with the certificate pin. Use `consumer-b` and `provider-b` tokens respectively. The Chromebook initiates outbound connections so no ChromeOS forwarding is needed.

```bash
python -m cxp --state ~/.cxp-member-b connect --role consumer --url https://192.168.1.20:8400 --pin PIN
python -m cxp --state ~/.cxp-member-b connect --role provider --url https://192.168.1.20:8400 --pin PIN
python -m cxp --state ~/.cxp-member-b provider --trusted-lab
```

## 4. Exchange computation

Keep broker and both providers running. In another Windows terminal:

```powershell
python -m cxp --state "$env:LOCALAPPDATA/cxp-member-a" submit --a 19 --b 23
python -m cxp --state "$env:LOCALAPPDATA/cxp-member-a" wait TASK_ID
python -m cxp --state "$env:LOCALAPPDATA/cxp-member-a" coop-balance
```

Replace TASK_ID with the returned ID. Member A has 7 units, B has 9 if this is the first successful task. A's own provider cannot claim it. In another Chromebook terminal:

```bash
python -m cxp --state ~/.cxp-member-b submit --a 8 --b 9
python -m cxp --state ~/.cxp-member-b wait TASK_ID
python -m cxp --state ~/.cxp-member-b coop-balance
```

Both should have 8 after the reverse exchange. Each balance view includes available units, reservations, earned/spent counters and recent receipts. The `coop-balance --role provider` option uses the provider credential. If the task stays queued, check the other member's provider is running and authenticated, available units are positive and the queue deadline has not expired. Ctrl+C stops processes. Keep credentials private. This setup is separate from previous federation tests; ordinary CXP brokers still work independently.
