"""
Persistent state store: local JSON files by default, PostgreSQL when
DATABASE_URL is set (free tiers: Supabase / Neon — same Postgres wire protocol).

Keys used: "alerts", "oi_snapshots", "score_history", "push_subs".
Values are JSON blobs in a single kv table (flowboard_kv) / build/state/<key>.json.
If the DB is unreachable or psycopg is missing, it transparently falls back to
files and backend_name() reports the degraded mode — the app never crashes
because of storage.
"""
import json
import os
import threading

from config_store import get_config

BASE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(os.path.dirname(BASE), "build")
STATE_DIR = os.path.join(BUILD, "state")
_lock = threading.Lock()
_db_failed = {"on": False}


def _safe_name(key):
    """File-backend filename must be Windows-safe (keys like 'demo_paper:user' contain ':')."""
    return "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in str(key))


def backend_name():
    url = (get_config().get("DATABASE_URL") or "").strip()
    if not url:
        return "file (build/state)"
    if _db_failed["on"]:
        return "file-fallback (DATABASE_URL set but DB unreachable/driver missing)"
    try:
        import psycopg  # noqa: F401
        return "postgresql (DATABASE_URL)"
    except Exception:
        return "file-fallback (psycopg driver missing — pip install psycopg[binary])"


def _pg():
    import psycopg
    url = (get_config().get("DATABASE_URL") or "").strip()
    conn = psycopg.connect(url, connect_timeout=5)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS flowboard_kv "
        "(k TEXT PRIMARY KEY, v JSONB NOT NULL, updated_at TIMESTAMPTZ DEFAULT now())")
    conn.commit()
    return conn


def get_json(key, default=None):
    url = (get_config().get("DATABASE_URL") or "").strip()
    if url and not _db_failed["on"]:
        try:
            with _pg() as conn:
                row = conn.execute("SELECT v FROM flowboard_kv WHERE k=%s", (key,)).fetchone()
                if row:
                    v = row[0]
                    return v if isinstance(v, (dict, list)) else json.loads(v)
                return default
        except Exception:
            _db_failed["on"] = True
    path = os.path.join(STATE_DIR, _safe_name(key) + ".json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def set_json(key, value):
    url = (get_config().get("DATABASE_URL") or "").strip()
    if url and not _db_failed["on"]:
        try:
            with _pg() as conn:
                conn.execute(
                    "INSERT INTO flowboard_kv(k, v) VALUES (%s, %s::jsonb) "
                    "ON CONFLICT (k) DO UPDATE SET v=EXCLUDED.v, updated_at=now()",
                    (key, json.dumps(value)))
                conn.commit()
            return True
        except Exception:
            _db_failed["on"] = True
    with _lock:
        os.makedirs(STATE_DIR, exist_ok=True)
        path = os.path.join(STATE_DIR, _safe_name(key) + ".json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(value, f)
        os.replace(tmp, path)
    return True
