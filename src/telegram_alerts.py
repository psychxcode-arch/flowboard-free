"""Free Telegram alerts via any personal Telegram bot (BotFather)."""
import json
import urllib.request

from config_store import get_config


def telegram_configured():
    cfg = get_config()
    return bool(cfg.get("TELEGRAM_BOT_TOKEN") and cfg.get("TELEGRAM_CHAT_ID"))


def send_telegram(text):
    """Returns (ok, message). Never raises."""
    cfg = get_config()
    token, chat = cfg.get("TELEGRAM_BOT_TOKEN"), cfg.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return False, "Telegram not configured (bot token / chat id settings me dalo — free hai, BotFather se banta hai)."
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    body = json.dumps({"chat_id": chat, "text": text, "disable_web_page_preview": True}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            d = json.loads(r.read().decode("utf-8", "ignore"))
            return bool(d.get("ok")), ("sent" if d.get("ok") else str(d)[:200])
    except Exception as e:
        return False, str(e)[:200]
