"""Runtime settings, shared by scanner and web server."""
import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Config:
    db: Path = Path("data/network.db")
    names: Path = Path("names.local.json")
    interface: str = "wlan0"
    interval: int = 30
    timeout: int = 25
    grace: int = 15
    misses: int = 3
    retention: int = 48 * 3600
    timezone: str = "Europe/Zurich"
    port: int = 8080
    max_addresses: int = 1024

    @classmethod
    def from_env(cls):
        cfg = cls(
            db=Path(os.getenv("MONITOR_DB", "data/network.db")),
            names=Path(os.getenv("MONITOR_NAMES", "names.local.json")),
            interface=os.getenv("MONITOR_INTERFACE", cls.interface),
            timezone=os.getenv("MONITOR_TIMEZONE", "Europe/Zurich"),
            port=int(os.getenv("MONITOR_PORT", "8080")),
            misses=int(os.getenv("MONITOR_MISSES", "3")),
            max_addresses=int(os.getenv("MONITOR_MAX_ADDRESSES", "1024")),
        )
        if not 1 <= cfg.port <= 65535 or not 1 <= cfg.misses <= 10:
            raise ValueError("Invalid port or missed-scan threshold")
        if not 4 <= cfg.max_addresses <= 4096:
            raise ValueError("MONITOR_MAX_ADDRESSES must be 4–4096")
        ZoneInfo(cfg.timezone)  # fail early if OS timezone database is missing
        return cfg
