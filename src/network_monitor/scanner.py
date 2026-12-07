"""Only scan the IPv4 subnet directly attached to the configured LAN interface."""
import ipaddress
import json
import logging
import os
import re
import subprocess
import time
from dataclasses import dataclass

from .db import Store

LOG = logging.getLogger(__name__)
MAC = re.compile(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}\Z")


@dataclass(frozen=True)
class Detection:
    mac: str
    ip: str
    vendor: str


def parse_output(output):
    """Parse arp-scan --plain tab-separated output; duplicate MACs collapse."""
    found = {}
    for line in output.splitlines():
        if not line.strip():
            continue
        parts = line.split(None, 2)
        if len(parts) < 2 or not MAC.fullmatch(parts[1]):
            raise ValueError("Unexpected arp-scan output format")
        ip = str(ipaddress.IPv4Address(parts[0]))
        mac = parts[1].lower()
        vendor = parts[2].strip()[:200] if len(parts) == 3 else "Unknown"
        found[mac] = Detection(mac, ip, vendor)
    return list(found.values())


def scan(cfg):
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,15}", cfg.interface):
        raise ValueError("Invalid LAN interface")
    if cfg.interface in {"lo", "tailscale0"}:
        raise ValueError("Select a physical LAN interface, not loopback/Tailscale")
    # Validate the attached subnet before arp-scan expands --localnet.
    result = subprocess.run(["ip", "-j", "-4", "addr", "show", "dev", cfg.interface],
                            capture_output=True, text=True, check=True, timeout=3)
    interfaces = json.loads(result.stdout)
    addresses = [a for i in interfaces if "UP" in i.get("flags", [])
                 for a in i.get("addr_info", []) if a.get("family") == "inet"]
    if len(addresses) != 1:
        raise ValueError("LAN interface must be UP with exactly one IPv4 address")
    a = addresses[0]
    network = ipaddress.IPv4Interface(f"{a['local']}/{a['prefixlen']}").network
    if network.num_addresses > cfg.max_addresses:
        raise ValueError(f"LAN subnet {network} exceeds configured address limit")
    result = subprocess.run(
        ["arp-scan", "--interface=" + cfg.interface, "--localnet", "--plain", "--ignoredups", "--retry=2"],
        capture_output=True, text=True, check=True, timeout=cfg.timeout,
        env={**os.environ, "LC_ALL": "C"},
    )
    if result.stderr.strip():
        LOG.warning("arp-scan diagnostic: %s", result.stderr.strip()[:400])
    found = parse_output(result.stdout)
    if any(ipaddress.IPv4Address(d.ip) not in network for d in found):
        raise ValueError("ARP reply outside configured LAN subnet")
    return found


def run_loop(cfg):
    store = Store(cfg)
    store.initialize()
    while True:
        started = time.monotonic()
        ts = int(time.time())
        try:
            found = scan(cfg)
            # An empty scan is ambiguous (interface/link outage vs. no devices).
            # Be conservative: never use it as evidence all devices disconnected.
            if not found:
                raise ValueError("No ARP replies; LAN availability unconfirmed")
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            LOG.warning("Scan failed: %s", exc)
            store.record(ts, None, str(exc)[:300])
        else:
            store.record(ts, found)
            LOG.info("Detected %d device(s)", len(found))
        time.sleep(max(0, cfg.interval - (time.monotonic() - started)))
