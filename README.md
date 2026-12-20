# Mac Bot Hosting
Self-hosted Discord bot hosting platform (FastAPI + MySQL + Docker). Owner: Mac GunJon.

## Run natively without Docker
Install Python 3.11+ and run:

    run_native.bat

Or:

    py -3 -m pip install -r backend/requirements.txt
    py -3 run_native.py

Native mode uses SQLite at `data/mac-gunjon.sqlite3` and starts bots as local processes. Docker and MySQL are not required. The app opens at `http://127.0.0.1:8808`. The native development admin defaults are `admin@macgunjon.local` / `ChangeMe123!`; change or remove these defaults before production use.

## Install on an Ubuntu server

Use Ubuntu 22.04/24.04 on a CPU/VM that exposes x86-64-v2 features to containers; the `mysql:8.4` image cannot start without them. The reported `Fatal glibc error: CPU does not support x86-64-v2` means the host must be upgraded or migrated to a compatible CPU profile. Set the DNS A record for `macbot.qd.je` to the server's public IPv4 address, and allow inbound ports 80/443. If the domain has an AAAA record, it must point to a working IPv6 address on that server. Do not upload the Windows `.env`, `data`, or `backups` folders; the installer must generate Linux secrets and paths.

1. Install Docker Engine and Compose from Docker's official Ubuntu repository:

       sudo apt-get update
       sudo apt-get install -y ca-certificates curl
       sudo install -m 0755 -d /etc/apt/keyrings
       sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
       sudo chmod a+r /etc/apt/keyrings/docker.asc
       echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
       sudo apt-get update
       sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin unzip git
       sudo systemctl enable --now docker

2. On Windows, package only the required source/configuration files from the project directory (this intentionally excludes `.env`, local databases, and backups):

       Compress-Archive -Path .\backend,.\db,.\frontend,.\runners,.\scripts,.\deploy,.\docker-compose.yml,.\install.sh,.\run_native.py,.\run_native.bat,.\README.md -DestinationPath .\mac-bot-hosting.zip -Force
       scp .\mac-bot-hosting.zip ubuntu@YOUR_SERVER_IP:/tmp/

3. On Ubuntu, unpack and run the installer:

       sudo mkdir -p /opt/mac-bot-hosting
       sudo unzip /tmp/mac-bot-hosting.zip -d /opt/mac-bot-hosting
       cd /opt/mac-bot-hosting
       sudo bash ./install.sh

   Enter the admin email and local proxy port when prompted. The installer generates database/JWT/encryption credentials, sets `.env` permissions to `600`, builds the bot runner images, binds the API only to `127.0.0.1` by default, and creates/enables `mac-bot-hosting.service`. It prints the initial admin password once; save it securely.

4. Configure HTTPS with Nginx on the same server, or use your existing reverse proxy:

       sudo apt-get install -y nginx certbot python3-certbot-nginx
       sudo cp /opt/mac-bot-hosting/deploy/nginx/mac-bot-hosting-limits.conf /etc/nginx/conf.d/mac-bot-hosting-limits.conf
       sudo cp /opt/mac-bot-hosting/deploy/nginx/mac-bot-hosting-proxy-headers.conf /etc/nginx/snippets/mac-bot-hosting-proxy-headers.conf
       sudo cp /opt/mac-bot-hosting/deploy/nginx/mac-bot-hosting.conf /etc/nginx/sites-available/mac-bot-hosting

   The template is configured for `macbot.qd.je`. Enable the site and request its certificate:

       sudo ln -s /etc/nginx/sites-available/mac-bot-hosting /etc/nginx/sites-enabled/mac-bot-hosting
       sudo nginx -t && sudo systemctl reload nginx
       sudo certbot --nginx -d macbot.qd.je

   The site will be available at `https://macbot.qd.je` after DNS and certificate setup. The provided proxy template includes WebSocket upgrades and basic request limits; public chat writes are rate-limited while message polling is not. If you chose a port other than `8808`, change each `127.0.0.1:8808` upstream in `/etc/nginx/sites-available/mac-bot-hosting` to that port. Keep the app port private; only expose HTTPS.

### Automatic redeploy on GitHub push

The installer creates `mac-bot-hosting-deploy.service`, which accepts signed GitHub push webhooks on `127.0.0.1:9001`. The Nginx template proxies `https://macbot.qd.je/deploy/github` to it. After DNS, Nginx and HTTPS are configured:

1. Copy the GitHub webhook secret printed by `install.sh` (or read `DEPLOY_WEBHOOK_SECRET` from `/opt/mac-bot-hosting/.env`) and keep it secret.
2. In GitHub: **Repository → Settings → Webhooks → Add webhook**.
3. Set Payload URL to `https://macbot.qd.je/deploy/github`, Content type to `application/json`, Secret to the value above, and choose **Just the push event**.
4. Set `DEPLOY_REPO_URL` and `DEPLOY_BRANCH` in `.env` if they differ from the installer defaults. Public HTTPS repositories work without a token; private repositories require server-side Git credentials configured for the deploy process.
5. Push to the configured branch. GitHub should receive `202 Deployment started`, and `/opt/mac-bot-hosting/deploy.log` will contain the deploy output.

To test locally on the server:

    sudo systemctl status mac-bot-hosting-deploy
    tail -f /opt/mac-bot-hosting/deploy.log

The deploy service fetches/reset-hard the configured branch, rebuilds the two bot runner images, and runs `docker compose -p gunjon up -d --build`. Local `.env`, host data, and backups are not fetched or deleted by the deploy script; do not store production `.env` in Git.

The stack runs detached and starts on reboot through systemd plus Docker's `unless-stopped` restart policy. Useful commands:

    sudo systemctl status mac-bot-hosting
    sudo systemctl restart mac-bot-hosting
    sudo systemctl stop mac-bot-hosting
    sudo docker compose -p gunjon ps
    sudo docker compose -p gunjon logs -f --tail=100

For code updates, upload the new source files without replacing `.env`, `data`, or `backups`, then run `sudo bash /opt/mac-bot-hosting/install.sh`. The API listens at `http://127.0.0.1:8808` by default; change `GUNJON_PORT` in the server's `.env` if needed. For direct access from a trusted LAN/VPN, set `GUNJON_BIND_IP` to the server's private IP (for example `192.168.1.100`) and `GUNJON_PORT=8808`, then rerun the installer. Do not expose this HTTP port to the public internet.

## Safe next to Coolify / ownCloud
Own directory, compose project `gunjon`, network `gunjon_core`/`gunjon_bots`, own MySQL volume, no published DB port. Nothing existing is modified.

## Accounts
Admin creates users in Admin → Users. Public sign-up can be closed: Admin → Content → `settings` → `"registration_enabled": false`.

## Plans and billing
Public plan buttons open WhatsApp at `01883800356` with the selected plan, price, and limits prefilled. Every plan, including Free, is active for 30 days. New users receive their initial 30-day cycle at signup; existing users with an assigned plan and no billing dates receive a 30-day grace period from the first startup after this update. Admin assignment starts a new cycle, and an admin can confirm paid renewals with **Renew 30d** in Admin → Users. Expired users can still sign in and view Billing, but cannot create or start bots; the background enforcement task stops their running bots. Payments are confirmed manually in WhatsApp, not processed by the website.

## Website logo
Open Admin → Branding to upload or replace the logo used on the public homepage and in both user and admin panels. PNG, JPEG, and WebP files up to 5 MB are supported. The logo is stored under `GUNJON_DATA_DIR` so it persists across restarts.

## Security model
- Bot containers: all capabilities dropped, no-new-privileges, read-only rootfs, non-root, memory/CPU/PID limits, private bind-mount of only their own folder, no Docker socket.
- API reaches Docker only through a filtered socket proxy (no volumes/swarm/secrets endpoints).
- Passwords Argon2; JWT; best-effort in-memory login throttling; bot tokens Fernet-encrypted; ZIP/path traversal guards; security headers + CSP.
- Remaining risk: the API container can create containers via the proxy. Keep the panel HTTPS-only, admin password strong.
- Native mode is for local development only. Bot code runs with the application user's host permissions and is not isolated; use the Docker deployment for multi-user hosting.

## Backup / restore
    scripts/backup.sh                       # DB dump + all data + .env (cron: 0 3 * * *)
    scripts/restore.sh backups/<folder>
Back up `.env` too: losing FERNET_KEY makes saved bot tokens unreadable. Backups contain credentials and user code; encrypt them and restrict off-host storage access.

## Security tests (run after install)
1. `docker inspect gunjon-bot-<id>` → CapDrop ALL, ReadonlyRootfs true, Privileged false.
2. In a bot run `import os; os.system("ls /var/run/docker.sock")` → must not exist.
3. Upload a ZIP containing `../../evil.txt` → must be rejected (400).
4. `curl /api/admin/users` without admin token → 401/403.
5. 11 wrong logins → 429.
6. Fork bomb / memory hog inside a bot → limited by pids/memory, host stays responsive.
7. `ss -tlnp | grep 3306` → MySQL not exposed.

## Known limits
Storage quota is app-level (checked on upload/edit); bots can still write beyond it through their own code, so add host-enforced disk quotas for a hard cap. Email verification, forgot-password, payment processing, and subscription upgrades are not implemented. Login throttling is in-memory and does not protect multi-instance deployments; apply rate limits at the HTTPS proxy. Console is output-only (no stdin).
# mac-bot-hosting
