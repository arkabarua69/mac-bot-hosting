import os, subprocess, threading, time
from pathlib import Path
import psutil

_processes = {}
_lock = threading.Lock()

class NativeProcess:
    def __init__(self, name, runtime, command, host_dir, token):
        self.name, self.runtime, self.command, self.host_dir, self.token = name, runtime, command, host_dir, token
        self.id = name
        self.popen = None
        self.log_path = Path(host_dir) / ".gunjon.log"
        self.attrs = {"State": {"Running": False, "ExitCode": 0}, "RestartCount": 0}

    def start(self):
        if self.popen and self.popen.poll() is None: return
        env = os.environ.copy()
        env.update({"DISCORD_TOKEN": self.token or "", "PYTHONUNBUFFERED": "1"})
        exe = "python" if self.runtime == "python" else ("node")
        command = self.command
        if command.strip().lower().startswith(("python ", "python3 ", "node ")):
            command = command
        else:
            command = f"{exe} {command}"
        with open(self.log_path, "ab", buffering=0) as log:
            self.popen = subprocess.Popen(command, cwd=self.host_dir, env=env, shell=True,
                                           stdout=log, stderr=subprocess.STDOUT)
        self.attrs["State"] = {"Running": True, "ExitCode": 0}

    def stop(self, timeout=10):
        if not self.popen or self.popen.poll() is not None:
            self.attrs["State"] = {"Running": False, "ExitCode": 0}; return
        try: self.popen.terminate(); self.popen.wait(timeout)
        except Exception:
            self.popen.kill()
        self.attrs["State"] = {"Running": False, "ExitCode": self.popen.returncode or 0}

    def reload(self):
        running = bool(self.popen and self.popen.poll() is None)
        self.attrs["State"] = {"Running": running, "ExitCode": 0 if running else (self.popen.returncode if self.popen else 0)}

    def logs(self, stream=False, follow=False, tail=200):
        def read():
            if not self.log_path.exists(): return b""
            data = self.log_path.read_bytes()
            lines = data.splitlines(True)
            return b"".join(lines[-tail:])
        if stream:
            def chunks():
                pos = 0
                while True:
                    if self.log_path.exists():
                        with open(self.log_path, "rb") as f:
                            f.seek(pos); chunk = f.read()
                            if chunk: pos += len(chunk); yield chunk
                    if not follow: break
                    time.sleep(.25)
            return chunks()
        return read()

    def stats(self, stream=False):
        cpu = ram = 0
        if self.popen:
            try:
                p = psutil.Process(self.popen.pid)
                cpu = p.cpu_percent(interval=None)
                ram = p.memory_info().rss / 1048576
            except Exception: pass
        return {"cpu_stats":{"cpu_usage":{"total_usage":cpu},"system_cpu_usage":100,"online_cpus":1,"precpu_stats":{"cpu_usage":{"total_usage":0}}},
                "precpu_stats":{"cpu_usage":{"total_usage":0},"system_cpu_usage":0},
                "memory_stats":{"usage":int(ram*1048576)}}

def get(name):
    with _lock:
        if name not in _processes: raise KeyError(name)
        p = _processes[name]; p.reload(); return p

def remove_container(name_or_id):
    p = _processes.pop(name_or_id, None)
    if p: p.stop()

def create_bot_container(bot_id, runtime, cmd, host_dir, token, lim, max_restarts):
    name = f"gunjon-bot-{bot_id}"
    remove_container(name)
    os.makedirs(host_dir, exist_ok=True)
    p = NativeProcess(name, runtime, cmd, host_dir, token)
    with _lock: _processes[name] = p
    return p

def run_install(runtime, host_dir, lim):
    requirements = Path(host_dir) / ("requirements.txt" if runtime == "python" else "package.json")
    if not requirements.exists(): return 0, "No dependency manifest found"
    command = "python -m pip install --target .deps -r requirements.txt" if runtime == "python" else "npm install --no-audit --no-fund"
    r = subprocess.run(command, cwd=host_dir, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)
    return r.returncode, r.stdout.decode(errors="replace")[-4000:]
