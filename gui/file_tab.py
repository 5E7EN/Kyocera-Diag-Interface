"""File pull tab: download files from device via diag shell."""

import os
import posixpath
import sys
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from . import styles
from .widgets import Card, Entry, Notice, Page, WrapLabel, set_enabled, set_visible
from core import diag


class FileTab(Page):
    def __init__(self, parent, session):
        super().__init__(
            parent,
            "Download files from the device, with the same access as the Shell tab's "
            "user. Large files may take a while.",
        )
        self.session = session
        self._pulling = False
        self._approved_path = ""  # Chosen in the dialog, which confirms overwrites

        self.diag_notice = self.add(Notice(self.content))
        body = self.add(Card(self.content)).body

        ttk.Label(body, text="File on the device", style="Card.TLabel").pack(anchor="w")
        self.remote_entry = Entry(body, placeholder="/path/on/device")
        self.remote_entry.pack(fill="x", pady=(4, 10))
        self.remote_entry.set("/vendor/bin/kdiag_common")

        ttk.Label(body, text="Save to", style="Card.TLabel").pack(anchor="w")
        row = ttk.Frame(body, style="Card.TFrame")
        row.pack(fill="x", pady=(4, 12))
        ttk.Button(row, text="Browse...", command=self._browse).pack(
            side="right", padx=(8, 0), fill="y"
        )
        self.local_entry = Entry(row, placeholder="Leave empty to choose when pulling")
        self.local_entry.pack(side="left", fill="both", expand=True)

        row = ttk.Frame(body, style="Card.TFrame")
        row.pack(fill="x")
        self.pull_btn = ttk.Button(
            row, text="Pull File", style="Accent.TButton", command=self._pull
        )
        self.pull_btn.pack(side="left")
        self.progress = ttk.Frame(row, style="Card.TFrame")
        self.progress_label = ttk.Label(self.progress, style="Card.Dim.TLabel")
        self.progress_label.pack(side="right", padx=(14, 0))
        self.progress_var = tk.DoubleVar(value=0)
        ttk.Progressbar(self.progress, variable=self.progress_var, maximum=100).pack(
            side="left", fill="x", expand=True
        )

        self.result_label = WrapLabel(body, style="Card.TLabel")

        for entry in (self.remote_entry, self.local_entry):
            entry.bind("<Return>", lambda e: self._pull())
        session.subscribe(self._render)

    def _render(self):
        session = self.session
        set_visible(self.diag_notice, not session.in_diag)
        if not session.in_diag:
            self.diag_notice.set_text(
                f"Requires Diag mode. Current state: {session.mode_name}. "
                "Switch modes in the Device tab."
            )
        set_enabled(self.pull_btn, session.in_diag and not session.busy)
        if self._pulling:
            self.progress.pack(side="left", fill="x", expand=True, padx=(14, 0))
        else:
            self.progress.pack_forget()

    def _show_result(self, text: str = "", kind: str = ""):
        self.result_label.configure(text=text, foreground=styles.KIND_COLORS[kind])
        if text:
            self.result_label.pack(fill="x", pady=(10, 0))
        else:
            self.result_label.pack_forget()

    def _browse(self) -> bool:
        options = {}
        if sys.platform != "darwin":
            # Without this, Linux shows an empty, disabled type list. On macOS it
            # would only add a cut-off "Format" row with a single choice.
            options["filetypes"] = [("All files", "*")]
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Save file as",
            initialfile=posixpath.basename(self.remote_entry.get().strip()),
            **options,
        )
        if not path:
            return False
        self.local_entry.set(path)
        self._approved_path = path
        return True

    def _pull(self):
        if self.session.busy or not self.session.in_diag:
            return
        remote = self.remote_entry.get().strip()
        if not remote:
            self._show_result("Enter the path of a file on the device.", "err")
            return
        if not self.local_entry.get().strip() and not self._browse():
            return

        entered = self.local_entry.get().strip()
        local = os.path.expanduser(entered)
        if os.path.isdir(local):
            local = os.path.join(local, posixpath.basename(remote))
        if (
            os.path.exists(local)
            and entered != self._approved_path
            and not messagebox.askyesno(
                "Replace file", f"{local} already exists.\n\nReplace it?", default="no"
            )
        ):
            return
        self._approved_path = ""

        self._pulling = True
        self.progress_var.set(0)
        self.progress_label.configure(text="Starting...")
        self._show_result()

        def _on_progress(offset, total):  # Called from the job's thread
            self.session.post(lambda: self._update_progress(offset, total))

        self.session.run(
            f"Pulling {posixpath.basename(remote)}",
            lambda: diag.pull_file(remote, local, progress_cb=_on_progress),
            lambda ok: self._on_done(ok, remote, local),
            lambda message: self._on_failed(remote, message),
            unsafe_to_close=True,
        )

    def _update_progress(self, offset: int, total: int):
        percent = offset / total * 100 if total > 0 else 0
        self.progress_var.set(percent)
        self.progress_label.configure(text=f"{offset:,} of {total:,} bytes")

    def _on_done(self, ok: bool, remote: str, local: str):
        if not ok:
            self._on_failed(remote, "check that the file exists and is readable.")
            return
        self._pulling = False
        self._show_result(f"Saved to {local}", "ok")
        self.session.set_status("File saved", "ok")

    def _on_failed(self, remote: str, message: str):
        self._pulling = False
        self._show_result(f"Could not pull {remote}: {message}", "err")
        self.session.set_status("File pull failed", "err")
