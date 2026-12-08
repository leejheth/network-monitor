# Home Network Monitor

A private, responsive IPv4 LAN presence dashboard for Raspberry Pi 1B+ and Python 3.9 or newer. No Docker, Node.js, external CDN, subscription, or third-party Python runtime dependencies. Astral uv builds the package and manages the local virtual environment and lockfile. SQLite is included in Python.

## What it does

- Starts an `arp-scan` on the selected local interface every 30 seconds (no overlapping scans, 25-second command timeout).
- Shows online and unconfirmed devices with their latest IP, MAC and device name. Select a device and choose **Hide** to move it to the expandable **Hidden devices** box. The box shows hidden devices detected within the past 48 hours. Select a hidden device and choose **Reveal** to show it again when it is online or unconfirmed. The browser remembers hide choices when devices age out and later return.
- Shows connection history for devices detected at least once in the past 48 hours, including devices that are currently offline. Devices in **Hidden devices** are excluded. The shared date/time axis uses `Europe/Zurich` by default. Expand a device to see when it was last online.
- One or two missed successful scans: unconfirmed. Three misses: offline, with the session ending at the last confirmed detection. A device that replies again starts a new session if the old one was closed.
- Failed, empty or missing scans are treated as unknown, not as evidence that devices disconnected. Amber denotes gaps in observation. Green denotes inferred presence between detections (not a guarantee of continuous association).
- Stores UTC Unix timestamps, sessions and scan health in SQLite. Deletes records older than 48 hours and clips long sessions at the cutoff during every scan, including failures, and at startup. API results are always filtered to the window. When the scanner is stopped no physical pruning runs until it restarts. SQLite secure deletion is enabled for database records, but this is not forensic erasure on flash media or in backups. Manually configured aliases are separate configuration, not historical data.
- Read-only, loopback-only HTTP dashboard with a password sign-in, intended to be accessed through Tailscale Serve. No external JS or CSS. Two independent systemd services restart after a crash/reboot.

**Limitations:** ARP detects responding IPv4 hosts on one layer-2 LAN, not the router's Wi-Fi association list. Ethernet devices also appear. Sleeping phones, client isolation, guest VLANs, IPv6-only hosts and rotating MAC addresses may distort the result. A short connection between scans can be missed. The scanner requires exactly one IPv4 address on its interface; default subnet limit 1024 addresses. Only scan a network you administer or have permission to monitor. Inform people whose device presence is tracked and only share with authorized users.

## 1. Develop on WSL

Extract the archive in the Linux filesystem (e.g. `~/projects`), not `/mnt/c` if possible. Commands below assume a Bash shell. The first `uv run` creates the project environment using an installed Python 3.9 or newer.

```bash
cd home-network-monitor
# Install a uv version with a compatible bundled backend if needed:
curl -LsSf https://astral.sh/uv/0.13.13/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv --version
uv run --locked --offline home-network-monitor demo
```

Open **http://localhost:8080** in the Windows browser (WSL normally forwards localhost). If 8080 is occupied, use `uv run --locked --offline home-network-monitor demo --port 8081`. Demo mode generates synthetic data covering the previous 48 hours, holds its timestamps fixed, and uses a temporary database. Stop with Ctrl+C.

To exercise sign-in in demo mode, create a local verifier and pass it to the demo. Use a browser that accepts Secure cookies on `http://localhost`, or open the demo through Tailscale HTTPS.

```bash
uv run --locked --offline home-network-monitor set-password --password-file password.hash
uv run --locked --offline home-network-monitor demo --password-file password.hash
```

`uv build --offline --no-sources` creates a source distribution and a wheel in `dist/`. Both include the dashboard HTML, CSS, and JavaScript. Use uv 0.13.x for offline builds and installs from a fresh checkout. It includes the compatible `uv_build` backend.

Do not create automated tests or add a test suite to this repository. Verify changes manually with the demo and, for scanning or deployment changes, the Pi checks below.

WSL2 normally runs behind a virtual network, so real ARP scanning there would observe the WSL virtual LAN rather than your physical home network. Use demo mode for UI development. The frontend refreshes every 30 seconds while visible and supports manual refresh.

### Git

The archive intentionally contains no `.git` history, no real MAC addresses, private database or virtual environment. Initialize your repository:

```bash
git init -b main
git add .
git status
git commit -m "Initial home network monitor"
```

If Git asks for identity, configure your own `user.name` and `user.email`. Add your own remote only if desired. Keep `names.local.json`, `data/`, `.venv/` and any production data out of Git. `names.example.json` contains fictional locally administered MACs.

## 2. Check the Pi before deployment

On the Pi, run:

```bash
uname -m
cat /etc/os-release
ip -br addr
free -m
sudo apt update
sudo apt install arp-scan iproute2 python3 tzdata curl ca-certificates
```

The system dependency list is tracked in `pyproject.toml` under `[tool.home-network-monitor.system-dependencies]`. Install those packages through APT for the workflows you use. Raspberry Pi OS already provides the base tools for installing the systemd services. Python's standard library provides `sqlite3` and `zoneinfo`, and the `tzdata` system package supplies the time zone database.

Raspberry Pi 1B+ uses ARMv6 and connects to Wi-Fi through a USB adapter. These instructions use `wlan0`. If `ip -br addr` shows a different interface on the LAN you want to monitor, use that name in the scan commands and set `MONITOR_INTERFACE` to match. Pi OS 32-bit ARMv6-compatible userspace is needed. Debian/Raspbian Bullseye normally has Python 3.9; a maintained OS/Python version is preferable for security. Do not expose Bullseye or this server directly to the internet.

```bash
curl -LsSf https://astral.sh/uv/0.13.13/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv --version
uv python find --offline --system --no-python-downloads --show-version /usr/bin/python3
# Select your actual physical LAN interface:
sudo arp-scan --interface=wlan0 --localnet --plain --ignoredups --retry=2
```

uv ships an ARMv6 binary (`arm-unknown-linux-musleabihf`). On the Pi, uv uses Raspberry Pi OS's Python at `/usr/bin/python3`, which must be version 3.9 or newer. If the scan fails, resolve the interface, permissions, adapter/link or router isolation first. A working Tailscale installation is not needed for the local scan.

If the Pi's Python reports missing `distutils` on Bullseye or Bookworm, install and check the matching system package before retrying. Python 3.12 and newer do not need this package.

```bash
sudo apt install python3-distutils
uv run --offline --no-project --no-python-downloads --python /usr/bin/python3 \
  python -I -B -c 'import distutils'
```

## 3. Transfer and install

From WSL, after committing the project, create a clean release archive:

```bash
git archive --format=tar.gz --prefix=home-network-monitor/ -o /tmp/home-network-monitor.tar.gz HEAD
scp /tmp/home-network-monitor.tar.gz YOUR_PI_USER@YOUR_PI_LAN_IP:~/
```

Replace the two placeholders. On the Pi:

```bash
cd ~
tar -xzf home-network-monitor.tar.gz
cd home-network-monitor
uv sync --locked --offline --python /usr/bin/python3 --no-python-downloads
sudo "$(command -v uv)" run --offline --no-sync \
  python -I -B -m network_monitor scan-once --interface wlan0
sudo bash deployment/install.sh "$(command -v uv)"
```

The installer uses uv, the checkout, and the lockfile to build and install the package offline into `/opt/home-network-monitor/.venv`. At boot, systemd launches the installed environment's Python directly, so the services can start independently of the checkout and the uv executable. Run the installer with sudo in an interactive terminal from your trusted checkout and with a trusted uv executable. It creates the service account `home-monitor` and prompts for a dashboard password the first time. It keeps the password verifier, settings, and database on upgrades and enables both services. Change the interface if necessary:

```bash
sudoedit /etc/home-network-monitor/monitor.env
sudo systemctl restart home-monitor-scanner home-monitor-web
sudo systemctl status home-monitor-scanner home-monitor-web --no-pager
sudo journalctl -u home-monitor-scanner -n 30 --no-pager
curl --fail http://127.0.0.1:8080/healthz
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/api/dashboard
```

Expect `ok` from `/healthz` and `401` from the unauthenticated API. Once signed in through the browser, wait for at least one completed scan and check that the dashboard shows **Scanner running**. The web process has no raw-socket capability and runs as an unprivileged account with read-only SQLite access. The scanner uses root UID with a capability bounding set of `CAP_NET_RAW`, a read-only system filesystem except its data directory, and no new privileges. Root UID is intentional for older Bullseye `arp-scan` versions which document a root requirement. The database is readable by the web service's group. Neither service opens a public port. The two service units are provided but have not been executed on actual Pi hardware.

## 4. Tailscale HTTPS access

After installing Tailscale on the Pi (resolve any APT download timeout first):

```bash
sudo systemctl enable --now tailscaled
sudo tailscale up
tailscale status
sudo tailscale serve --bg 8080
tailscale serve status
```

The last command prints the private HTTPS URL. Enable MagicDNS/HTTPS when prompted. On your phone, connect to Tailscale, open the URL, and enter the dashboard password. This works on home Wi-Fi and remotely over cellular or other Wi-Fi. The server binds to `127.0.0.1`. For a direct LAN-only browser session, use an SSH tunnel (`ssh -L 8080:127.0.0.1:8080 YOUR_PI_USER@YOUR_PI_LAN_IP`) and open `http://localhost:8080` in a browser that supports Secure cookies on localhost.

For your friend: share only the Pi node using Tailscale's device sharing, have them accept with their own Tailscale account, and limit access in your tailnet policy to TCP 443 on the Pi. Check existing broad grants/ACLs: rules are additive. Test that the friend can open the dashboard but cannot reach SSH (22) or other services. Do not enable Funnel, public port forwarding or subnet routing for this app. Avoid sharing the node until your access policy is verified. Serve/HTTPS and sharing behavior must be verified on your actual Tailscale installation and plan. The software needs no paid hosting.

Tailscale Serve terminates HTTPS and enforces tailnet access. The app checks a shared dashboard password and keeps sessions in memory for up to eight hours. **Sign out** revokes the current session. Restarting the web service revokes all sessions. The Python HTTP server is intended for private loopback use behind Serve.

To change the dashboard password on the Pi, run the following commands in an interactive terminal. The verifier is a salted scrypt hash at `/etc/home-network-monitor/password.hash`, readable by root and the `home-monitor` group. The service requires this file to start.

```bash
sudo "$(command -v uv)" run --offline --no-project --no-config --no-python-downloads \
  --python /opt/home-network-monitor/.venv \
  python -I -B -m network_monitor set-password --group home-monitor
sudo systemctl restart home-monitor-web
```

## 5. Custom device names

Once real devices are detected, find their MAC addresses in the dashboard. On the Pi:

```bash
sudoedit /etc/home-network-monitor/names.json
```

Example JSON (replace these fictional MACs):

```json
{
  "02:00:00:00:00:01": "Home Router",
  "02:00:00:00:00:68": "My iPhone"
}
```

Names are read on dashboard refresh; no restart required. For development, use `names.local.json` at the repository root. Names are owner-managed on the filesystem; no browser editing endpoint is provided. The scanner does not attempt reverse DNS or hostname discovery.

## 6. Configuration and operations

| Setting (environment variable) | Default | Purpose |
| --- | --- | --- |
| `MONITOR_INTERFACE` | `wlan0` | physical LAN interface |
| `MONITOR_DB` | `data/network.db` | runtime SQLite path (systemd uses `/var/lib/home-network-monitor/network.db`) |
| `MONITOR_NAMES` | `names.local.json` | alias file |
| `MONITOR_TIMEZONE` | `Europe/Zurich` | display timezone |
| `MONITOR_PORT` | `8080` | localhost web port |
| `MONITOR_MISSES` | `3` | successful misses before offline |
| `MONITOR_MAX_ADDRESSES` | `1024` | subnet limit (4–4096; larger may time out) |

Scan interval and history retention are fixed at 30 seconds / 48 hours in `src/network_monitor/config.py`. The default `/24` LAN is comfortably within the limit. A slow scan may take up to 25 seconds; actual observation timestamps are scan start times, not individual packet arrival times. Pi time must be synchronized (check `timedatectl`); a backwards clock jump pauses recording until timestamps become monotonic again. UTC storage avoids DST jumps; the browser formats local dates. Historical IP shown is the latest IP, not an IP per session. The database uses transactions, no external server, and a bounded history; SD card wear remains a consideration for continuous use.

To update, commit changes in WSL, transfer a fresh `git archive`, extract on Pi and rerun installer. This keeps `/etc` and `/var/lib` data. To stop:

```bash
sudo systemctl disable --now home-monitor-web home-monitor-scanner
sudo tailscale serve --bg 8080 off
```

No database is deleted by stopping the services. To remove all history deliberately, stop services and remove the state database yourself; restarting scanner creates a new one.

## 7. Source tree

```text
home-network-monitor/
├── pyproject.toml              uv build configuration and CLI entry point
├── uv.lock                     generated lockfile
├── src/network_monitor/
│   ├── __init__.py
│   ├── __main__.py              CLI: demo, scan, scan-once, serve, init-db, set-password
│   ├── config.py               environment and constants
│   ├── scanner.py              arp-scan subprocess + parser + scheduling
│   ├── db.py                   SQLite, retention, presence and unknown gaps
│   ├── demo.py                 synthetic, temporary database
│   ├── auth.py                 scrypt password verification and sessions
│   ├── web.py                  bounded HTTP origin + read-only JSON API
│   ├── templates/{index.html,login.html}
│   └── static/{style.css,app.js}
├── deployment/                 systemd services, environment, installer
├── names.example.json
├── .gitignore
└── README.md
```

References: [uv platform support](https://docs.astral.sh/uv/reference/platforms/), [Debian Bullseye arp-scan manual](https://manpages.debian.org/bullseye/arp-scan/arp-scan.1.en.html), [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve), [Tailscale sharing](https://tailscale.com/docs/features/sharing).
