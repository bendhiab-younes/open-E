"""Data directory and config.json (secrets, pairing state, mode, base URL override)."""
import json
import os
import secrets
from pathlib import Path


def data_dir():
    d = Path(os.environ.get("OPEN_E_HOME") or (Path.home() / ".open_e"))
    d.mkdir(parents=True, exist_ok=True)
    return d


DEFAULTS = {
    "public_base_url": None,   # Local-mode override (your own port forward / tunnel)
    "paired": False,
    "mode": "local",           # "local" | "tunnel"   ("relay" arrives in v1.1)
    "relay_url": None,         # reserved for v1.1
    "attention_meter": False,  # opt-in outside Local mode
}


def load(d):
    path = Path(d) / "config.json"
    cfg = dict(DEFAULTS)
    if path.exists():
        cfg.update(json.loads(path.read_text(encoding="utf-8")))
    # "secret" is the API key and never leaves this machine. "relay_secret" signs
    # tracker IDs now, and in v1.1 doubles as the shared secret with the Worker.
    missing = [k for k in ("secret", "relay_secret") if not cfg.get(k)]
    for k in missing:
        cfg[k] = secrets.token_urlsafe(24)
    if missing:
        save(d, cfg)
    return cfg


def save(d, cfg):
    path = Path(d) / "config.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    os.replace(str(tmp), str(path))
    try:
        os.chmod(str(path), 0o600)
    except OSError:
        pass
