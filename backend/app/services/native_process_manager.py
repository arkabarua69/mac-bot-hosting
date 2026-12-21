import os, re, shlex, shutil, subprocess, sys, threading, time
from pathlib import Path
import psutil

_processes = {}
_lock = threading.Lock()

def load_bot_env(host_dir, env):
    env_path = Path(host_dir) / ".env"
    if not env_path.is_file():
        return
    try:
        for raw_line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if value and value[0:1] in ("'", '"') and value[-1:] == value[0]:
                value = value[1:-1]
            if key:
                env[key] = value
    except OSError:
        return

def find_managed_python():
    candidates = [
        os.getenv("GUNJON_PYTHON_BIN"),
        "/opt/mac-bot-hosting/.venv/bin/python",
        sys.executable,
        shutil.which("python3"),
        shutil.which("python"),
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None

def bot_python(host_dir):
    venv_python = Path(host_dir) / ".venv" / "bin" / "python"
    if venv_python.is_file():
        return str(venv_python)
    return find_managed_python()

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
        load_bot_env(self.host_dir, env)
        exe = bot_python(self.host_dir) if self.runtime == "python" else (shutil.which("node") if self.runtime == "node" else None)
        command = self.command
        if exe:
            if self.runtime == "python":
                if re.match(r"^\s*(python3(?:\.\d+)?|python)\b", command, re.IGNORECASE):
                    command = re.sub(r"^\s*(python3(?:\.\d+)?|python)\b", shlex.quote(exe), command, count=1, flags=re.IGNORECASE)
                else:
                    command = f"{shlex.quote(exe)} {command}"
            elif re.match(r"^\s*node\b", command, re.IGNORECASE):
                command = re.sub(r"^\s*node\b", shlex.quote(exe), command, count=1, flags=re.IGNORECASE)
            else:
                command = f"{shlex.quote(exe)} {command}"
        else:
            if self.runtime == "python":
                command = f"python {command}"
            elif self.runtime == "node":
                command = f"node {command}"
        deps_dir = Path(self.host_dir) / ".deps"
        if deps_dir.is_dir():
            old_path = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = str(deps_dir) + (os.pathsep + old_path if old_path else "")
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
    if runtime == "python":
        base_python = find_managed_python()
        if not base_python:
            return 1, "Python 3 was not found on this host"
        venv_python = Path(host_dir) / ".venv" / "bin" / "python"
        uv = shutil.which("uv")
        if uv:
            prepare = subprocess.run([uv, "venv", "--python", base_python, str(Path(host_dir) / ".venv")],
                                     cwd=host_dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
            if prepare.returncode != 0:
                output = prepare.stdout.decode(errors="replace")
                return prepare.returncode, output[-4000:]
            command = [uv, "pip", "install", "--python", str(venv_python), "-r", str(requirements)]
        else:
            prepare = subprocess.run([base_python, "-m", "venv", str(Path(host_dir) / ".venv")],
                                     cwd=host_dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
            if prepare.returncode != 0:
                output = prepare.stdout.decode(errors="replace")
                return prepare.returncode, output[-4000:]
            command = [str(venv_python), "-m", "pip", "install", "-r", str(requirements)]
        r = subprocess.run(command, cwd=host_dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)
    else:
        r = subprocess.run("npm install --no-audit --no-fund", cwd=host_dir, shell=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)
    return r.returncode, r.stdout.decode(errors="replace")[-4000:]
