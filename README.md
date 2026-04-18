# Mr.Telephone — Invite-Only Phone Review Site
### mrtelephone.fun

---

## Running Locally

**Requires:** Python 3.8+ (no other dependencies)

```bash
python3 server.py
```

Open: **http://localhost:3000**

On the very first run the server prints a bootstrap invite link to create the first account:

```
  ────────────────────────────────────────────────────
  First run detected — use this link to register
  the first account:

  http://localhost:3000/register?code=<code>
  ────────────────────────────────────────────────────
```

---

## Deploying to mrtelephone.fun

### 1 — Namecheap DNS
In Namecheap → Domain List → **mrtelephone.fun** → Manage → Advanced DNS:

| Type     | Host | Value          | TTL       |
|----------|------|----------------|-----------|
| A Record | @    | your VPS IP    | Automatic |
| A Record | www  | your VPS IP    | Automatic |

Delete any default Namecheap parking records. DNS usually propagates within 10–30 minutes.

### 2 — Upload files to your VPS
From your Mac terminal, inside this folder:

```bash
scp -r . root@YOUR.VPS.IP:/opt/mrtelephone
```

### 3 — Run the deploy script
```bash
ssh root@YOUR.VPS.IP
cd /opt/mrtelephone
chmod +x deploy.sh
./deploy.sh
```

When prompted:
- **Domain:** `mrtelephone.fun`
- **Email:** your email address (for SSL certificate alerts)

The script handles everything: nginx, firewall, HTTPS (Let's Encrypt), and a systemd service that keeps the app running and restarts it automatically on crash or reboot.

### 4 — Done
Visit **https://mrtelephone.fun** — your first-run invite link will be printed at the end of the deploy script.

---

## Managing the live server

| Task | Command |
|------|---------|
| View live logs | `journalctl -u mrtelephone -f` |
| Restart app | `systemctl restart mrtelephone` |
| Stop app | `systemctl stop mrtelephone` |
| Renew SSL (auto, but manual if needed) | `certbot renew` |
| Update app files | `scp -r . root@YOUR.VPS.IP:/opt/mrtelephone` then `systemctl restart mrtelephone` |

---

## Features

- **Search** — Look up any phone number or name
- **Add** — Add a phone number with an optional name/label
- **Review** — Leave star ratings (1–5) and written reviews
- **Invite-only** — Members generate single-use invite codes to share

## Files

```
server.py        ← Python HTTP server (run this)
db.py            ← SQLite database setup & helpers
deploy.sh        ← One-command VPS deployment script
data.db          ← Created automatically on first run
public/
  index.html     ← Search + invite management
  phone.html     ← Phone detail & reviews
  login.html     ← Login page
  register.html  ← Registration (requires invite code)
  style.css      ← Shared styles
```

## Changing the Port

```bash
PORT=8080 python3 server.py
```
