# Windows + Chromebook (Debian) quick start

Use only your own devices on a trusted LAN. Do not set router port forwarding, or expose the broker publicly. This arrangement deliberately puts the incoming HTTPS listener on Windows so ChromeOS Linux only needs outbound access. Stop any previous CXP instance before starting another. Earlier IDCRP/CEE credentials are not reused.

**Upgrading an existing CXP broker:** stop all CXP processes and copy the entire private `~/.cxp-pre0` state directory to a secure local backup before launching pre9. (On Windows this is normally `$HOME\.cxp-pre0`.) Keep state off OneDrive or other synced/network filesystems, even if the extracted source is on OneDrive. Pre9 automatically migrates the database on broker startup and deliberately blocks older brokers from opening the migrated format. For a downgrade restore the pre-upgrade backup; never edit or delete the migration marker. No new credentials are needed.

## Windows: broker and consumer

Extract the ZIP and open PowerShell in `cxp-v0.1` (the folder containing the `cxp` package).

```
python -m pip install -r requirements.txt
python -m cxp init
ipconfig
python -m cxp broker --bind 192.168.1.20 --port 8400 --trusted-lab
```

Replace 192.168.1.20 in every command with your actual Windows private IPv4 address from ipconfig before running. For a one-host demo use 127.0.0.1 in all commands instead. If you already initialized CXP pre0, skip `init` and use `python -m cxp info`; your existing state is migrated as described above. Keep this terminal open. `init` generates a certificate, its SHA256 pin and three distinct tokens. Save the pin and tokens privately. Run `python -m cxp info` in a second terminal if needed. If Windows Firewall prompts, only allow on your trusted private network. If blocked, configure an inbound TCP 8400 rule restricted to the private profile and local subnet; remove it afterward. 

Open a second PowerShell in the same folder and connect as consumer (replace YOUR_PIN with the actual 64-character fingerprint):

```
python -m cxp connect --role consumer --url https://192.168.1.20:8400 --pin YOUR_PIN
```

Enter the `consumer` token when prompted (input hidden). The pairing uses out-of-band pin verification before the token is sent. This step is normally needed only once. To change the broker pin or address, delete the local `consumer.json` in `~/.cxp-pre0` and pair again after independently verifying the new pin. Do not delete the broker identity/database.

## Chromebook: provider

Extract the ZIP in Linux files. Open Debian Terminal. Install a supported Node.js (22 or later; verify the Debian package version before relying on it) and Python. If your Debian repository has Node 22+, these commands work:

```
sudo apt update
sudo apt install -y python3 python3-venv python3-pip nodejs
node --version
cd ~/cxp-v0.1
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

If `node --version` is older, install a supported Node.js version using the official instructions at https://nodejs.org/en/download before proceeding. No Node installation is needed on Windows unless it also acts as a provider or runs the demo.

```
python -m cxp connect --role provider --url https://192.168.1.20:8400 --pin YOUR_PIN
node independent/cxp.cjs provider ~/.cxp-pre0/provider.json --trusted-lab
```

Skip `connect` if you have a working pre0 provider configuration. Replace the IP if changed, and enter the `provider-a` token from Windows when prompted. Keep the provider terminal open. There is no need for ChromeOS Linux port forwarding. If connection fails, confirm both devices are on the same trusted Wi-Fi and the Windows firewall allows the listener. If TLS pin verification fails, stop and check the pin locally on Windows; never bypass it.

## Windows: submit work

In the second Windows terminal (consumer):

```
python -m cxp submit --a 17 --b 25
```

Copy the returned `task_id` (not a token). Then:

```
python -m cxp wait TASK_ID
```

Expected final state `SUCCEEDED`, with `result` equal to `{"outcome":"ok","value":42}`. Chromebook provider should log the same task ID and result. This demonstrates remote portable computation, not a speedup.

Optional: install Node.js 22+ on Windows, open a third terminal, `python -m cxp connect --role provider --url https://192.168.1.20:8400 --pin YOUR_PIN`, enter `provider-b` token, and run `python -m cxp provider --trusted-lab`. Both providers now pull jobs independently. Submit several tasks; one task is not automatically split between computers.

Stop all processes using Ctrl+C when finished. Do not leave this pre9 broker running unattended.

The original Python provider remains available; see INTEROP.md for JavaScript alternatives. No public deployment.

For the pre4 batch experiment, see BATCH.md.

Optional Debian provider guard: `python -m cxp provider --trusted-lab --strict-linux --metrics` after installing `libseccomp2` and `util-linux`. See PERFORMANCE-SECURITY.md. Windows uses ordinary trusted-lab provider mode.

## Pre6: automatic allocation

With the ordinary broker and paired consumer/provider running, follow ALLOCATION.md. Install Node.js 22+ on the consumer too (it runs the local baseline). Calibrate with the actual LAN providers, then run `python -m cxp allocate --size 2000000 --chunks 8 --workers 2`. The result may legitimately prefer local. Recalibrate after broker restart or provider changes.

For the optional private gateway adapter, see GATEWAY-QUICKSTART.md. Do not expose it or the broker publicly.

## Storage health (pre9)

After starting the pre9 broker at least once, stop it and run `python -m cxp storage-info --check` from a separate terminal (use the same `--state` if you selected a custom state directory). It reports the active/retained counts and SQLite quick-check result without printing credentials or workloads. `quick_check: ["ok"]` is a database consistency check, not a security or service-readiness certificate. The independent synthetic benchmark is `python tests/storage_load.py`.
