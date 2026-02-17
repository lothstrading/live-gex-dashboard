# Live GEX Web App

This project turns your options gamma exposure workflow into a real-time web dashboard with login.

## Features
- Authenticated login (session-based)
- Live updates every 2 minutes (Server-Sent Events)
- Generated GEX image panel in dashboard
- Symbol + expiration + reference date + multiplier controls (displayed beside image)
- GEX by strike (calls/puts), total GEX, max positive/negative GEX
- RTH Fibonacci levels from the most recent trading session on/before reference date

## Setup

1. Create and activate a virtual environment.
2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Set credentials and secret key (required for multi-user access):

```bash
export APP_USERNAME="your-user"
export APP_PASSWORD="strong-password"
export APP_SECRET_KEY="replace-with-a-long-random-secret"
```

4. Run the server:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

5. Open `http://localhost:8000/login`.

## Render (Free) Deployment

1. Push this project to GitHub.
2. In Render, choose **New +** > **Blueprint** and select your repo.
3. Render will detect `render.yaml` and create the web service with `plan: free`.
4. Set required environment variables in Render:
   - `APP_USERNAME`
   - `APP_PASSWORD`
   - `APP_SECRET_KEY`
5. Deploy and open the service URL.

Files used for Render:
- `render.yaml`
- `requirements.txt`
- `app/main.py`

## Notes
- Data source is Yahoo Finance via `yfinance`; options/price are near real-time and may be delayed depending on feed/market.
- Render free services can spin down after inactivity, so first request may be slow while waking up.
- Do not hardcode secrets/webhook URLs in source code.
- For internet deployment, put this behind HTTPS (for example: Nginx + TLS) and use a production session secret.
