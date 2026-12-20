import os
import copy
import json
from pathlib import Path
from typing import Dict, Any, List

def _get_writable_dir(preferred_path: Path, fallback_rel: str) -> Path:
    try:
        preferred_path.mkdir(parents=True, exist_ok=True)
        # Test write
        test_file = preferred_path / ".test_write"
        test_file.touch()
        test_file.unlink()
        return preferred_path
    except (PermissionError, OSError):
        fallback = Path(__file__).resolve().parent.parent / fallback_rel
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback

CONFIG_DIR = _get_writable_dir(Path.home() / ".config" / "liquid_audio", ".config")
CONFIG_FILE = CONFIG_DIR / "config.json"
CACHE_DIR = _get_writable_dir(Path.home() / ".cache" / "liquid_audio", ".cache")
DEFAULT_DOWNLOAD_DIR = _get_writable_dir(Path.home() / "Music" / "LiquidAudio", "Music/LiquidAudio")


DEFAULT_CONFIG: Dict[str, Any] = {
    "local_dirs": [
        str(Path(__file__).resolve().parent.parent / "Music"),
        str(Path.home() / "Music")
    ],
    "subsonic": {
        "enabled": False,
        "name": "My Navidrome / Subsonic",
        "url": "",
        "username": "",
        "password": "",
        "legacy_auth": False
    },
    "audio": {
        "gapless": True,
        "crossfade": 2,
        "ao": "pipewire,pulse,alsa",
        "volume": 85,
        "prefer_lossless": True
    },
    "downloads": {
        "dir": str(DEFAULT_DOWNLOAD_DIR),
        "format": "flac"  # or 'opus', 'mp3'
    },
    "server": {
        "host": "127.0.0.1",
        "port": 54321
    }
}

class ConfigManager:
    def __init__(self):
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        Path(DEFAULT_CONFIG["downloads"]["dir"]).mkdir(parents=True, exist_ok=True)
        self.config = self.load()

    def load(self) -> Dict[str, Any]:
        if not CONFIG_FILE.exists():
            cfg = copy.deepcopy(DEFAULT_CONFIG)
            self.save(cfg)
            return cfg
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                user_cfg = json.load(f)
            # Merge with defaults safely without mutating DEFAULT_CONFIG
            cfg = copy.deepcopy(DEFAULT_CONFIG)
            for k, v in user_cfg.items():
                if isinstance(v, dict) and k in cfg and isinstance(cfg[k], dict):
                    cfg[k] = {**cfg[k], **v}
                else:
                    cfg[k] = v
            return cfg
        except Exception as e:
            print(f"[Config] Error loading config: {e}. Using defaults.")
            return copy.deepcopy(DEFAULT_CONFIG)

    def save(self, config: Dict[str, Any] = None) -> None:
        if config is not None:
            self.config = config
        try:
            tmp_file = CONFIG_FILE.with_suffix(".tmp")
            with open(tmp_file, "w", encoding="utf-8") as f:
                json.dump(self.config, f, indent=2)
            tmp_file.replace(CONFIG_FILE)
        except Exception as e:
            print(f"[Config] Error saving config: {e}")

    def get(self, key: str, default: Any = None) -> Any:
        return self.config.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self.config[key] = value
        self.save()

config_manager = ConfigManager()
