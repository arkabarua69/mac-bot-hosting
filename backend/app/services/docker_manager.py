"""Bot runtime backend. Docker remains the default; native process mode is used without Docker."""
from ..config import settings

if settings.PROCESS_BACKEND.lower() == "native":
    from . import native_process_manager as _native
    ensure_bot_network = lambda: None
    get = _native.get
    remove_container = _native.remove_container
    create_bot_container = _native.create_bot_container
    run_install = _native.run_install
    def stop_bot_container(bot_id, timeout=5):
        try: container = _native.get(f"gunjon-bot-{bot_id}")
        except KeyError: return False
        container.stop(timeout=timeout)
        return True
else:
    import docker
    client = docker.DockerClient(base_url=settings.DOCKER_HOST)
    def ensure_bot_network():
        try: client.networks.get(settings.BOT_NETWORK)
        except docker.errors.NotFound: client.networks.create(settings.BOT_NETWORK, driver="bridge")
    def get(cid): return client.containers.get(cid)
    def stop_bot_container(bot_id, timeout=5):
        try: container = client.containers.get(f"gunjon-bot-{bot_id}")
        except docker.errors.NotFound: return False
        container.stop(timeout=timeout)
        return True
    def remove_container(name_or_id):
        if not name_or_id: return
        try: client.containers.get(name_or_id).remove(force=True)
        except docker.errors.NotFound: pass
    def _image(rt): return settings.BOT_IMAGE_PYTHON if rt == "python" else settings.BOT_IMAGE_NODE
    def _common(lim, host_dir, tmp):
        return dict(working_dir="/bot", volumes={host_dir: {"bind": "/bot", "mode": "rw"}}, network=settings.BOT_NETWORK,
            mem_limit=f"{lim['ram_mb']}m", memswap_limit=f"{lim['ram_mb']}m", nano_cpus=int(float(lim["cpu_limit"]) * 1e9),
            pids_limit=int(lim["pids_limit"]), cap_drop=["ALL"], security_opt=["no-new-privileges:true"],
            read_only=True, tmpfs={"/tmp": tmp}, user="1000", privileged=False)
    def create_bot_container(bot_id, runtime, cmd, host_dir, token, lim, max_restarts):
        remove_container(f"gunjon-bot-{bot_id}")
        policy = {"Name": "on-failure", "MaximumRetryCount": max_restarts} if max_restarts > 0 else {"Name": "no"}
        return client.containers.create(_image(runtime), command=["sh", "-c", cmd], name=f"gunjon-bot-{bot_id}",
            environment={**ENV, "DISCORD_TOKEN": token or ""}, restart_policy=policy,
            labels={"gunjon.bot": str(bot_id)}, tty=True, **_common(lim, host_dir, "size=64m,noexec"))
    def run_install(runtime, host_dir, lim):
        if runtime == "python":
            cmd = 'if [ -f requirements.txt ]; then pip install --no-cache-dir -r requirements.txt --target /bot/.deps; else echo "No requirements.txt found"; fi'
        else:
            cmd = 'if [ -f package.json ]; then npm install --no-audit --no-fund; else echo "No package.json found"; fi'
        c = client.containers.run(_image(runtime), ["sh", "-c", cmd], detach=True, environment=ENV, **_common(lim, host_dir, "size=256m"))
        try:
            code, out = c.wait(timeout=900)["StatusCode"], c.logs().decode(errors="replace")[-4000:]
            return code, out
        finally: c.remove(force=True)
ENV = {"HOME": "/tmp", "PYTHONPATH": "/bot/.deps", "NODE_PATH": "/bot/node_modules", "PYTHONUNBUFFERED": "1"}
