import os
import sys
import json
from pathlib import Path
from datetime import datetime, timezone, timedelta

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
MEDIA_DIR = BASE_DIR / "media_vault"

DATA_DIR.mkdir(parents=True, exist_ok=True)
MEDIA_DIR.mkdir(parents=True, exist_ok=True)

ENV_FILE = BASE_DIR / ".env"

def load_env():
    env_vars = {}
    if ENV_FILE.exists():
        with open(ENV_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, val = line.split("=", 1)
                    env_vars[key.strip()] = val.strip()
    return env_vars

ENV = load_env()

def _get_config(keys, default=""):
    for key in keys:
        val = os.getenv(key) or ENV.get(key)
        if val:
            return val
    return default

PAGE_ID = _get_config(["PAGE_ID", "FB_PAGE_ID"], "")
PAGE_ACCESS_TOKEN = _get_config(["PAGE_ACCESS_TOKEN", "FB_PAGE_ACCESS_TOKEN"], "")

# West Africa Time (Northern Nigeria - UTC+1)
WAT_TZ = timezone(timedelta(hours=1))

def now_wat() -> datetime:
    return datetime.now(WAT_TZ)

# Adaptive Page-Stage Velocity Profiles (WAT / UTC+1)
STAGE_1_SLOTS = ["06:30", "13:30", "17:30", "20:30"]  # 0-499 followers: 4 prime slots/day (Incubation & Trust)
STAGE_2_SLOTS = ["05:30", "09:30", "13:30", "17:30", "21:00"]  # 500-4,999 followers: 5 slots/day (Momentum)
STAGE_3_SLOTS = ["01:15", "05:30", "08:30", "11:45", "14:45", "18:00", "21:15"]  # 5,000+ followers: 7 slots/day (Authority)

TIMEZONE = os.getenv("TIMEZONE", ENV.get("TIMEZONE", "Africa/Lagos"))
POST_TIMES = [
    t.strip()
    for t in os.getenv("POST_TIMES", ENV.get("POST_TIMES", ",".join(STAGE_1_SLOTS))).split(",")
    if t.strip()
]
MIN_REEL_DURATION_SEC = int(os.getenv("MIN_REEL_DURATION_SEC", ENV.get("MIN_REEL_DURATION_SEC", "15")))
MAX_REEL_DURATION_SEC = int(os.getenv("MAX_REEL_DURATION_SEC", ENV.get("MAX_REEL_DURATION_SEC", "120")))

QUEUE_FILE = DATA_DIR / "queue.json"
HISTORY_FILE = DATA_DIR / "history.json"
SCHOLARS_FILE = DATA_DIR / "scholars.json"
ANALYTICS_CACHE_FILE = DATA_DIR / "analytics_cache.json"


def atomic_write_json(path: Path, data) -> None:
    """
    Writes JSON atomically via /tmp + shutil.move so disk pressure or process restarts
    can NEVER leave queue.json or history.json half-written/corrupted.
    """
    import shutil
    import tempfile

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = Path(tempfile.gettempdir()) / f"poj_{path.name}_{os.getpid()}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    shutil.move(str(tmp_path), str(path))


def safe_read_json_list(path: Path) -> list:
    """
    Reads a JSON list safely. If the file was truncated mid-write (e.g. Errno 28),
    automatically salvages all complete JSON objects from the prefix and repairs the file!
    """
    path = Path(path)
    if not path.exists():
        return []
    try:
        raw = path.read_text(encoding="utf-8", errors="replace").strip()
        if not raw:
            atomic_write_json(path, [])
            return []
        data = json.loads(raw)
        return data if isinstance(data, list) else []
    except Exception as e:
        print(f"[SELF-HEAL] Repairing corrupted JSON file {path.name} ({e})...")
        salvaged = []
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")
            decoder = json.JSONDecoder()
            idx = raw.find("{")
            while idx != -1 and idx < len(raw):
                try:
                    obj, end_idx = decoder.raw_decode(raw, idx)
                    if isinstance(obj, dict) and obj.get("id"):
                        salvaged.append(obj)
                    idx = raw.find("{", end_idx)
                except json.JSONDecodeError:
                    break
            atomic_write_json(path, salvaged)
            print(f"[SELF-HEAL] Recovered {len(salvaged)} valid item(s) in {path.name}!")
        except Exception as e2:
            print(f"[SELF-HEAL] Resetting unreadable {path.name}: {e2}")
            try:
                atomic_write_json(path, salvaged)
            except Exception:
                pass
        return salvaged


if not QUEUE_FILE.exists():
    atomic_write_json(QUEUE_FILE, [])

if not HISTORY_FILE.exists():
    atomic_write_json(HISTORY_FILE, [])


def pull_state_from_github() -> bool:
    """
    Pulls latest data/queue.json and data/history.json from GitHub Cloud before
    appending new items locally so local WhatsApp ingests never conflict with 24/7 Cloud runs.
    """
    import subprocess

    try:
        git_dir = BASE_DIR / ".git"
        if not git_dir.exists():
            return False
        res = subprocess.run(
            ["git", "pull", "--rebase", "--autostash", "origin", "main"],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=25,
        )
        return res.returncode == 0
    except Exception as e:
        print(f"[!] Cloud pull warning: {e}")
        return False


def sync_state_to_github(commit_msg: str = "Auto: Sync queue and history state [skip ci]") -> bool:
    """
    Automatically commits and pushes data/queue.json and data/history.json to GitHub
    so the 24/7 GitHub Actions / Render Cloud runner always has the latest queued videos
    even if the laptop is subsequently turned off.
    """
    import subprocess

    try:
        git_dir = BASE_DIR / ".git"
        if not git_dir.exists():
            return False
        subprocess.run(["git", "add", "data/queue.json", "data/history.json", "media_vault"], cwd=str(BASE_DIR), capture_output=True, timeout=20)
        res = subprocess.run(["git", "commit", "-m", commit_msg], cwd=str(BASE_DIR), capture_output=True, text=True, timeout=15)
        if res.returncode == 0:
            subprocess.run(["git", "pull", "--rebase", "--autostash", "origin", "main"], cwd=str(BASE_DIR), capture_output=True, timeout=25)
            subprocess.run(["git", "push", "origin", "main"], cwd=str(BASE_DIR), capture_output=True, timeout=30)
            print("[CLOUD SYNC] Synced queue & history to GitHub Cloud (Abujaphar01/princess-of-jannah).")
            return True
    except Exception as e:
        print(f"[!] Cloud sync warning: {e}")
    return False
