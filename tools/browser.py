"""Isolate the Linux desktop opener from the interactive terminal."""
import subprocess
import threading
import webbrowser

from core.logger import get_logger

log = get_logger("browser")


def _reap(process):
    code = process.wait()
    if code:
        log.warning("Desktop URL handler exited with status %d after dispatch.", code)


def open(url: str) -> bool:
    controller = webbrowser.get()
    if type(controller) is not webbrowser.BackgroundBrowser:
        return webbrowser.open(url)
    # BackgroundBrowser normally inherits the CLI streams. Descendants can
    # keep them open or write Chromium diagnostics into the next prompt.
    argv = [controller.name, *(arg.replace("%s", url) for arg in controller.args)]
    process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        code = process.wait(timeout=0.075)
    except subprocess.TimeoutExpired:
        threading.Thread(target=_reap, args=(process,), daemon=True).start()
        return True
    if code:
        log.warning("Desktop URL handler exited with status %d.", code)
    return code == 0
