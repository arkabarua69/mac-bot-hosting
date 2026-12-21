# Mac Bot Hosting

Ubuntu VPS deployment uses a HAProxy load balancer on `0.0.0.0:8808` with the native app backend on `0.0.0.0:8809`. Docker and reverse proxies are not used.

## VPS install

Upload or clone the complete project on the Ubuntu VPS, then run from the project directory:

```bash
sudo bash ./install_native.sh
```

The installer validates required project files, copies the project to `/opt/mac-bot-hosting`, creates a virtual environment, generates the server `.env`, configures systemd and HAProxy, starts both services, and waits for the public load-balancer health endpoint.
The installer uses uv-managed Python 3.12 for dependency compatibility, independent of Ubuntu's distro codename; Python 3.14 is not used.

Open the app using the VPS public IP:

```text
http://<VPS_PUBLIC_IP>:8808
```

Allow port `8808` in the VPS firewall/security group:

```bash
sudo ufw allow 8808/tcp
```

Useful commands:

```bash
sudo systemctl status mac-bot-hosting haproxy
sudo systemctl restart mac-bot-hosting
sudo systemctl restart haproxy
sudo journalctl -u mac-bot-hosting -f
sudo haproxy -c -f /etc/haproxy/haproxy.cfg
```
