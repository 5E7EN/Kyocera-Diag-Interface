"""Main application window with tabbed interface."""

import sys
import tkinter as tk
from tkinter import ttk, messagebox

from . import styles
from .credits_dialog import show_credits
from .device_tab import DeviceTab
from .file_tab import FileTab
from .selinux_tab import SELinuxTab
from .session import Mode, Session
from .shell_tab import ShellTab
from .widgets import set_enabled


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Kyocera Diag Interface")

        # "-zoomed" only exists on X11; Windows and macOS use the window state
        if sys.platform in ("win32", "darwin"):
            self.state("zoomed")
        else:
            self.attributes("-zoomed", True)

        styles.apply_theme(self)
        self._set_minimum_size()

        self.session = Session(self)
        self._build_ui()
        self.session.subscribe(self._render)

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        if sys.platform == "darwin":
            self.createcommand("tk::mac::Quit", self._on_close)

        # Initial device detection
        self.after(200, self.session.detect)

    def _set_minimum_size(self):
        """Leave room for the content at the user's font scaling."""
        width, height = styles.text_size(101, 34)
        self.minsize(
            min(max(width, 750), self.winfo_screenwidth()),
            min(max(height, 550), self.winfo_screenheight()),
        )

    def _build_ui(self):
        # Top bar: title, live device mode, detect and info buttons
        top = ttk.Frame(self)
        top.pack(fill="x", padx=styles.PAGE_PAD, pady=(12, 10))
        ttk.Label(top, text="Kyocera Diag Interface", style="Title.TLabel").pack(
            side="left"
        )
        ttk.Button(top, text="Info", command=lambda: show_credits(self)).pack(
            side="right"
        )
        self.detect_btn = ttk.Button(top, text="Detect", command=self.session.detect)
        self.detect_btn.pack(side="right", padx=8)
        self.mode_label = ttk.Label(top)
        self.mode_label.pack(side="right", padx=(0, 8))

        # Status bar - pack before the notebook so it keeps its space
        bar = ttk.Frame(self, style="Card.TFrame")
        bar.pack(fill="x", side="bottom")
        self.activity = ttk.Progressbar(bar, mode="indeterminate", length=120)
        self.status_label = ttk.Label(
            bar, style="Status.TLabel", padding=(styles.PAGE_PAD, 5)
        )
        self.status_label.pack(side="left", fill="x", expand=True)

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True)
        self.device_tab = DeviceTab(self.notebook, self.session)
        self.shell_tab = ShellTab(self.notebook, self.session)
        self.selinux_tab = SELinuxTab(self.notebook, self.session)
        self.file_tab = FileTab(self.notebook, self.session)
        self.notebook.add(self.device_tab, text="Device")
        self.notebook.add(self.shell_tab, text="Shell")
        self.notebook.add(self.selinux_tab, text="SELinux")
        self.notebook.add(self.file_tab, text="File Pull")
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

    def _render(self):
        session = self.session
        set_enabled(self.detect_btn, not session.busy)

        text = session.mode_name
        if session.busy and session.mode == Mode.DISCONNECTED:
            text = "Looking for a device"
        elif session.model:
            text += f"  ·  {session.model}"
        self.mode_label.configure(text=f"●  {text}", foreground=session.mode_color)

        self.status_label.configure(
            text=session.status, foreground=styles.KIND_COLORS[session.status_kind]
        )
        if session.busy and not self.activity.winfo_manager():
            self.activity.pack(side="right", padx=styles.PAGE_PAD)
            self.activity.start(15)
        elif not session.busy and self.activity.winfo_manager():
            self.activity.stop()
            self.activity.pack_forget()

    def _on_tab_changed(self, event=None):
        page = self.nametowidget(self.notebook.select())
        if sys.platform == "darwin":
            self.after_idle(page.force_redraw)
        if page is self.shell_tab:
            page.focus_input()

    def _on_close(self):
        if self.session.unsafe_to_close and not messagebox.askyesno(
            "Still working",
            f"{self.session.busy} is not finished. "
            "Closing now could leave it half done.\n\nClose anyway?",
            icon="warning",
            default="no",
        ):
            return
        self.destroy()
