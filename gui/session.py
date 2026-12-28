"""Shared device state, and the only place device work is started from.

Every tab uses the same USB connection, so work runs one job at a time on a
background thread. Results come back through a queue that the Tk thread drains;
worker threads never touch Tk themselves.
"""

import queue
import threading
from dataclasses import dataclass

from . import styles
from core import device, diag

Mode = device.DeviceMode

# Mode -> (name, color)
MODES = {
    Mode.DISCONNECTED: ("Disconnected", styles.FG_DIM),
    Mode.ADB: ("ADB Mode", styles.SUCCESS),
    Mode.ADB_UNAUTHORIZED: ("ADB Unauthorized", styles.ERROR),
    Mode.CDROM: ("CDROM Mode", styles.WARNING),
    Mode.DIAG: ("Diag Mode", styles.ACCENT),
}


@dataclass
class DiagInfo:
    """Everything read from a device in Diag mode."""

    values: dict  # diag.probe() results
    selinux_running: str  # "permissive", "enforcing" or "" when unknown
    shell_user: str


def read_diag_info() -> DiagInfo:
    """Read the device. Blocking: call from a job."""
    values = diag.probe()

    running = _try_command("getenforce 2>&1").strip().lower()
    if running not in ("permissive", "enforcing"):
        running = ""

    # "uid=1000(system) gid=..." -> "system"
    user = "system"
    identity = _try_command("id 2>&1")
    if "uid=" in identity and "(" in identity:
        user = identity.split("(", 1)[1].split(")", 1)[0]

    return DiagInfo(values, running, user)


def _try_command(command: str) -> str:
    try:
        return diag.exec_command(command) or ""
    except Exception:
        return ""


def _read_model(mode):
    """Return the model name, or None. Not knowing it never blocks anything."""
    readers = {
        Mode.ADB: device.get_device_model_adb,
        Mode.DIAG: device.get_device_model_diag,
    }
    try:
        model = readers[mode]() if mode in readers else None
    except Exception:
        return None
    return model if model != "device" else None


class Session:
    POLL_MS = 40

    def __init__(self, root):
        self._root = root
        self._queue = queue.Queue()
        self._listeners = []
        self._job_id = 0

        self.mode = Mode.DISCONNECTED
        self.model = None
        self.detail = None  # (text, kind) outcome of the last device action
        self.in_fastboot = False
        self.info = None
        self.info_error = ""

        self.busy = ""  # Name of the running job
        self.unsafe_to_close = False
        self.status = "Ready"
        self.status_kind = ""

        self._poll()

    # -- State ---------------------------------------------------------------

    @property
    def mode_name(self) -> str:
        return MODES[self.mode][0]

    @property
    def mode_color(self) -> str:
        return MODES[self.mode][1]

    @property
    def in_diag(self) -> bool:
        return self.mode == Mode.DIAG

    def subscribe(self, callback):
        """Call back now and after every change."""
        self._listeners.append(callback)
        callback()

    def _notify(self):
        for callback in self._listeners:
            callback()

    def set_status(self, text: str, kind: str = ""):
        self.status = text
        self.status_kind = kind
        self._notify()

    # -- Jobs ----------------------------------------------------------------

    def run(self, name, work, done, failed, unsafe_to_close=False) -> bool:
        """Run work() in the background, then done(result) or failed(message).

        Returns False without doing anything when another job is running.
        """
        if self.busy:
            return False
        self._job_id += 1
        job_id = self._job_id
        self.busy = name
        self.unsafe_to_close = unsafe_to_close
        self.set_status(f"{name}...")

        def _worker():
            try:
                result = work()
            except (Exception, SystemExit) as e:
                message = str(e) or type(e).__name__
                self.post(lambda: self._finish(job_id, failed, message))
            else:
                self.post(lambda: self._finish(job_id, done, result))

        threading.Thread(target=_worker, daemon=True).start()
        return True

    def _finish(self, job_id, callback, value):
        if job_id != self._job_id:
            return  # Abandoned
        self.busy = ""
        self.unsafe_to_close = False
        try:
            callback(value)
        finally:
            self._notify()

    def abandon(self, status: str):
        """Stop waiting for the current job and ignore its result."""
        self._job_id += 1
        self.busy = ""
        self.unsafe_to_close = False
        self.set_status(status)

    def post(self, callback):
        """Run callback on the Tk thread. Safe to call from a job."""
        self._queue.put(callback)

    def _poll(self):
        self._root.after(self.POLL_MS, self._poll)
        while True:
            try:
                callback = self._queue.get_nowait()
            except queue.Empty:
                return
            callback()

    # -- Device actions ------------------------------------------------------

    def detect(self):
        def _work():
            mode = device.detect_mode()
            return mode, _read_model(mode)

        self.run(
            "Detecting device",
            _work,
            lambda result: self._set_device(*result),
            self._device_error("Detection failed"),
        )

    def switch_to_diag(self):
        def _work():
            ok, message = device.switch_to_diag()
            mode = device.detect_mode()
            return mode, self.model or _read_model(mode), ok, message

        def _done(result):
            mode, model, ok, message = result
            self._set_device(mode, model, message, "ok" if ok else "err")

        self.run(
            "Switching to Diag mode",
            _work,
            _done,
            self._device_error("Switch failed"),
            unsafe_to_close=True,
        )

    def reboot(self):
        mode = self.mode
        self.run(
            "Rebooting device",
            lambda: device.reboot(mode),
            lambda _: self._set_device(
                Mode.DISCONNECTED,
                None,
                "The device is rebooting. Click Detect once it is back on.",
            ),
            self._device_error("Reboot failed"),
            unsafe_to_close=True,
        )

    def reboot_to_fastboot(self):
        failed = self._device_error("Fastboot reboot failed")

        def _done(result):
            ok, message = result
            if ok:
                self.in_fastboot = True
                self._set_device(Mode.DISCONNECTED, None, message, "ok")
            else:
                failed(message)

        self.run(
            "Rebooting to fastboot",
            device.reboot_to_fastboot,
            _done,
            failed,
            unsafe_to_close=True,
        )

    def refresh_info(self):
        self.run(
            "Reading device info",
            read_diag_info,
            lambda info: self.set_info(info, "Device info updated"),
            lambda message: self.set_info(None, message, "err"),
        )

    def set_info(self, info, message: str, kind: str = ""):
        self.info = info
        self.info_error = "" if info else message
        self.set_status(message, kind)

    def _device_error(self, prefix: str):
        def _failed(message):
            self.detail = (f"{prefix}: {message}", "err")
            self.set_status(prefix, "err")

        return _failed

    def _set_device(self, mode, model, detail: str = "", kind: str = ""):
        self.mode = mode
        self.model = model
        self.detail = (detail, kind) if detail else None
        self.info = None
        self.info_error = ""
        if mode != Mode.DISCONNECTED:
            self.in_fastboot = False
        self.set_status(f"Device: {self.mode_name}")
        if self.in_diag:
            self.refresh_info()
