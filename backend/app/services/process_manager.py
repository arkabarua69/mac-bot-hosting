"""Native bot process runtime. Docker is not used."""
from . import native_process_manager as _native

ensure_bot_network = lambda: None
get = _native.get
remove_container = _native.remove_container
create_bot_container = _native.create_bot_container
run_install = _native.run_install

def stop_bot_container(bot_id, timeout=5):
    try:
        container = _native.get(f"gunjon-bot-{bot_id}")
    except KeyError:
        return False
    container.stop(timeout=timeout)
    return True
