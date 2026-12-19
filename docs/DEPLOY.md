# Free deploy — 3 options (sab free tier)

## Option 1: Render (recommended, 2 minute, koi card nahi)

1. Repo GitHub pe push karo (ye repo already `flowboard-free` naam se ready hai — dekho README).
2. Browser me kholo: `https://render.com/deploy?repo=<https://github.com/psychxcode-arch/flowboard-free>`
   → "Sign in with GitHub" (free account) → Render blueprint (`render.yaml`) auto-detect hoga.
3. **Deploy** dabao. 2–4 minute me `https://flowboard-free.onrender.com` live.
4. Keys (optional): Render dashboard → Environment → apni free Dhan/Angel/Telegram keys add karo
   (git me kabhi nahi). Bina keys ke bhi site poori chalti hai (Yahoo free feed).

Free tier limits (honest): service **15 min idle pe so jati hai**, pehli request pe ~1 min cold-start.
Scan cache memory me rehta hai, isliye pehla scan har cold-start ke baad 12–30 sec lega.
Telegram alerts sirf tabhi fire honge jab service jaag rahi ho ya alert-check scan request se trigger ho —
24×7 chahiye to Option 3 dekho.

## Option 2: Hugging Face Spaces (Docker, free)

1. https://huggingface.co — free account → Create Space → SDK: Docker.
2. Is repo ko Space repo me push karo (Dockerfile ready hai: port 8765, gunicorn).
3. Space Settings → Variables and secrets me keys add karo (optional).

## Option 3: Always-on free (Oracle Cloud Always Free VM)

1. https://cloud.oracle.com/free — Always Free ARM VM (no recurring charge).
2. VM pe Docker install karke is repo ka Dockerfile chalao, port 8765 kholo.
3. Ye 24×7 on rehta hai — Telegram alerts sabse reliable yahi chalega.

## Local (abhi ke liye)

```powershell
cd src; python app.py   # http://127.0.0.1:8765
```

## Security notes

- `.env` gitignored hai — keys sirf local `.env` ya hosting dashboard env vars me rakho.
- UI kabhi full key nahi dikhata (sirf `****last4`).
- Agar repo kabhi public ho aur galti se key commit ho jaye to turant key revoke karke naya banao.
