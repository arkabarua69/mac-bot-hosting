#!/usr/bin/env python3
import hashlib
import hmac
import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parents[1]
DEPLOY_SCRIPT = PROJECT_DIR / "deploy" / "redeploy.sh"
PORT = int(os.environ.get("DEPLOY_WEBHOOK_PORT", "9001"))
SECRET = os.environ.get("DEPLOY_WEBHOOK_SECRET", "")
BRANCH = os.environ.get("DEPLOY_BRANCH", "main")


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/deploy/github":
            self.send_error(404)
            return
        if not SECRET:
            self.send_error(503, "Deploy webhook secret is not configured")
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_error(400)
            return
        if length <= 0 or length > 10 * 1024 * 1024:
            self.send_error(400)
            return

        payload = self.rfile.read(length)
        signature = self.headers.get("X-Hub-Signature-256", "")
        expected = "sha256=" + hmac.new(SECRET.encode(), payload, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            self.send_error(401)
            return
        if self.headers.get("X-GitHub-Event") != "push":
            self.send_error(202, "Ignored event")
            return

        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            self.send_error(400)
            return
        if data.get("ref") != f"refs/heads/{BRANCH}":
            self.send_error(202, "Ignored branch")
            return

        log = PROJECT_DIR / "deploy.log"
        with log.open("ab", buffering=0) as output:
            subprocess.Popen(
                ["/bin/bash", str(DEPLOY_SCRIPT)],
                cwd=str(PROJECT_DIR),
                env=os.environ.copy(),
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )

        self.send_response(202)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"Deployment started\n")

    def log_message(self, format_string, *args):
        sys.stderr.write("%s - - [%s] %s\n" % (self.address_string(), self.log_date_time_string(), format_string % args))


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
