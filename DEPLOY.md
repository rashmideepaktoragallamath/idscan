# Deploying IDScan

Two parts go to two places:

| Part | Where | Why |
|---|---|---|
| Web UI (`frontend/`) | Vercel | Static-style Next.js site, free tier is enough |
| Scanner API (`backend/`) | An always-on server with 4 GB RAM | PaddleOCR is too big for Vercel (Python functions are capped at 500 MB, request bodies at 4.5 MB) and must stay loaded in memory |

The browser sends the image straight to the API, so Vercel's body limit never applies.

## Where to host the API (prices checked 16-17 Dec 2026, USD, check again before paying)

| Option | Specs | Price | Notes |
|---|---|---|---|
| **AWS Lightsail, Mumbai** (recommended) or **DigitalOcean** | 2 vCPU, 4 GB RAM, 80 GB disk | $24 per month each | Fixed price, close to India, full control. You must set up HTTPS (steps below). DigitalOcean also lists a Bangalore datacentre; confirm the Droplet region when you create it. |
| Google Cloud Run, one instance kept running | 2 vCPU, 4 GiB | about $39 per month (my calculation from Google's idle-instance rates, 30-day month, extra for scan time) | HTTPS included, no server to maintain, but billing setup is more involved |
| Render | 1 vCPU, 2 GB | $25 per month (4 GB is $85) | Easiest: connect GitHub and it deploys. 2 GB may be too small for PaddleOCR |
| Hetzner | 2 vCPU, 4 GB | about EUR 5.49 per month | Cheapest, but only in Europe and a third-party review found all plans unavailable in autumn 2026 |

Why Lightsail or DigitalOcean: the price does not change with traffic, the server stays on (no sleeping and
no slow first load), and one 4 GB machine is enough for the first version. Ask your mentor whether Apsis or
your college has cloud credits before you pay.

I have **not measured** PaddleOCR's memory. After the first deployment, run `docker stats` during a scan. If
it stays well under 1.5 GB you can move to the 2 GB plan ($12).

## 1. Deploy the API on a server (Lightsail or DigitalOcean)

1. Create an Ubuntu 24.04 server with 4 GB RAM. Note its public IP address.
2. Get a name for it, for example `api.yourdomain.com`, and add an **A record** pointing to the server's IP.
   No domain? A free name from duckdns.org works too. HTTPS needs a name; the Vercel site cannot call a plain
   `http://` address.
3. In the server's firewall allow ports **22, 80 and 443** only.
4. Log in over SSH and install Docker:
   ```bash
   curl -fsSL https://get.docker.com | sh
   ```
5. Get the code onto the server (push the repo to GitHub first, then clone it):
   ```bash
   git clone https://github.com/<you>/idscan.git
   cd idscan/deploy
   cp .env.example .env
   nano .env        # set API_DOMAIN and ALLOWED_ORIGINS
   ```
6. Start it. The first build takes several minutes because it downloads the OCR models:
   ```bash
   docker compose up -d --build
   ```
7. Check it: open `https://api.yourdomain.com/health`. You should see `{"status":"ok"}`.

To update later: `git pull` then `docker compose up -d --build`.

## 2. Deploy the UI on Vercel

1. Push the repo to GitHub.
2. On vercel.com choose Add New, then Project, and import the repo.
3. Set **Root Directory** to `frontend`.
4. Add an environment variable: `NEXT_PUBLIC_API_URL` = `https://api.yourdomain.com`
5. Deploy. Copy the site address (for example `https://idscan.vercel.app`).
6. On the server, put that exact address in `deploy/.env` as `ALLOWED_ORIGINS`, then run
   `docker compose up -d` again. Without this step the browser blocks the calls.

Every push to `main` redeploys the UI automatically.

## Before real use

- **The API has no login.** Anyone who knows its address can send documents to it. Before sharing the link
  beyond the team, add a shared secret or sign-in and rate limiting.
- **Registration:** if businesses will use this to verify Aadhaar holders, UIDAI requires registration as an
  Offline Verification Seeking Entity (https://uidai.gov.in/en/ovse). Confirm with your mentor.
- **Authenticity:** the tool reads what is printed. It does not check UIDAI's digital signature, so it cannot
  prove a document is genuine.
- Use only dummy or your own documents for testing and demos.
