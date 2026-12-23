# Running the public demo (laptop + free tunnel + Vercel)

Use sample cards only. While the tunnel is open, anyone with the link can send files to this laptop.

You need three PowerShell windows. Replace `YOUR-VERCEL-ADDRESS` with the exact address people open
(the main one, not a per-deployment address), for example `https://something.vercel.app`.

## 1. Backend (window 1)
```
cd D:\Apsis\idscan\backend
.venv\Scripts\activate
$env:ALLOWED_ORIGINS="YOUR-VERCEL-ADDRESS,http://localhost:3000"
uvicorn app.main:app --port 8000
```
Wait for "Application startup complete".

## 2. Tunnel (window 2)
```
cloudflared tunnel --url http://localhost:8000
```
Copy the `https://....trycloudflare.com` address it prints. Open it with `/health` added: it must show `{"status":"ok"}`.

## 3. Tell the UI the new address (window 3), every time the tunnel address changes
```
cd D:\Apsis\idscan\frontend
npx vercel env rm NEXT_PUBLIC_API_URL production
npx vercel env add NEXT_PUBLIC_API_URL production
npx vercel --prod
```
Paste the tunnel address with no `/` at the end. If it says the value ends with whitespace, choose "Trim whitespace".

## 4. Test
Open the main Vercel address on a phone and scan a sample card.

## When finished
Press Ctrl+C in window 1 and window 2 so nothing stays public.

## If it fails
| What you see | Likely cause |
|---|---|
| "The scanning server ... did not respond" | Page opened from the wrong address (CORS), backend not running, tunnel closed, or the tunnel address changed |
| `/health` does not load | Backend or tunnel not running. A new tunnel can need 1-2 minutes before it resolves |
| `OPTIONS /api/scan 400` in window 1 | `ALLOWED_ORIGINS` missing or wrong when the backend started |
| "Too many scans" | The 10-per-minute limit: wait a minute |
| Vercel asks to log in | Deployment Protection > Vercel Authentication is on |
