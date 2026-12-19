"""Local config store for free BYOK (bring-your-own-key) credentials.

Keys are read from environment variables first (Render/hosting dashboard),
then from src/.env next to this file (local use). The .env file is gitignored
and values are NEVER returned to the browser — only masked hints.
"""
import os

BASE = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(BASE, ".env")

KEYS = [
    "DHAN_CLIENT_ID", "DHAN_ACCESS_TOKEN",
    "ANGEL_API_KEY", "ANGEL_CLIENT_CODE", "ANGEL_PIN", "ANGEL_TOTP_SECRET",
    "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID",
    "OI_PROVIDER",  # auto | dhan | angel | nse | none
    "DATABASE_URL",  # optional Postgres (Supabase/Neon free) — env/dashboard se set karo, file me likhne par ehtiyat
    "VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT",
]


def _read_file():
    out = {}
    if os.path.exists(ENV_PATH):
        with open(ENV_PATH, encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def get_config():
    cfg = _read_file()
    for k in KEYS:
        if os.environ.get(k):
            cfg[k] = os.environ[k]
    return cfg


def save_settings(updates):
    """updates: {KEY: value}; value '__clear__' removes the key."""
    cfg = _read_file()
    for k, v in (updates or {}).items():
        if k not in KEYS:
            continue
        if v == "__clear__":
            cfg.pop(k, None)
        elif v:
            cfg[k] = str(v).strip()
    lines = [f"{k}={cfg[k]}" for k in KEYS if cfg.get(k)]
    with open(ENV_PATH, "w", encoding="utf-8") as f:
        f.write("# FlowBoard Free local secrets — gitignored, never commit this file.\n")
        f.write("\n".join(lines) + ("\n" if lines else ""))
    return cfg


def mask(v):
    if not v:
        return None
    return "****" + v[-4:] if len(v) > 4 else "****"


def status():
    cfg = get_config()
    return {
        "dhan": {"configured": bool(cfg.get("DHAN_CLIENT_ID") and cfg.get("DHAN_ACCESS_TOKEN")),
                 "clientId": mask(cfg.get("DHAN_CLIENT_ID", ""))},
        "angel": {"configured": bool(cfg.get("ANGEL_API_KEY") and cfg.get("ANGEL_CLIENT_CODE")
                                     and cfg.get("ANGEL_PIN") and cfg.get("ANGEL_TOTP_SECRET")),
                  "clientCode": mask(cfg.get("ANGEL_CLIENT_CODE", ""))},
        "telegram": {"configured": bool(cfg.get("TELEGRAM_BOT_TOKEN") and cfg.get("TELEGRAM_CHAT_ID")),
                     "chatId": mask(cfg.get("TELEGRAM_CHAT_ID", ""))},
        "oiProvider": cfg.get("OI_PROVIDER") or "auto",
        "database": {"configured": bool(cfg.get("DATABASE_URL"))},
        "push": {"configured": bool(cfg.get("VAPID_PUBLIC_KEY") and cfg.get("VAPID_PRIVATE_KEY"))},
    }
