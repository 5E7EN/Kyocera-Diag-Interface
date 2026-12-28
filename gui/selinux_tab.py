"""SELinux tab: how SELinux starts, how it runs now, and changing it."""

from tkinter import ttk, messagebox

from . import styles
from .device_tab import confirm_reboot
from .session import read_diag_info
from .widgets import Card, Notice, Page, WrapLabel, set_enabled, set_visible
from core import diag

STATE_COLORS = {"Permissive": styles.SUCCESS, "Enforcing": styles.FG_PRIMARY}


class SELinuxTab(Page):
    def __init__(self, parent, session):
        super().__init__(
            parent,
            "Enforcing, the default, blocks anything the device's security policy does "
            "not allow. Permissive allows it and only records it.",
        )
        self.session = session
        self._error = ""

        self.diag_notice = self.add(Notice(self.content))

        card = self.add(Card(self.content))
        states = ttk.Frame(card.body, style="Card.TFrame")
        states.pack(fill="x")
        self.running_label = self._add_state(states, 0, "Running now")
        self.setting_label = self._add_state(states, 1, "After a reboot")

        self.error_label = WrapLabel(
            card.body, style="Card.TLabel", foreground=styles.ERROR
        )

        self.buttons = ttk.Frame(card.body, style="Card.TFrame")
        self.buttons.pack(fill="x", pady=(14, 0))
        self.permissive_btn = ttk.Button(
            self.buttons,
            text="Set Permissive",
            style="Accent.TButton",
            command=lambda: self._change("permissive", diag.FACTORY_PERMISSIVE),
        )
        self.permissive_btn.pack(side="left", padx=(0, 8))
        self.enforcing_btn = ttk.Button(
            self.buttons,
            text="Restore Enforcing",
            command=lambda: self._change("enforcing", diag.FACTORY_CLEAR),
        )
        self.enforcing_btn.pack(side="left")
        self.refresh_btn = ttk.Button(
            self.buttons, text="Refresh", command=session.refresh_info
        )
        self.refresh_btn.pack(side="right")

        self.reboot_notice = self.add(
            Notice(self.content, "Reboot the device to apply the change.")
        )
        self.reboot_btn = ttk.Button(
            self.reboot_notice.body,
            text="Reboot Device",
            style="Small.TButton",
            command=lambda: confirm_reboot(session),
        )
        self.reboot_btn.pack(anchor="w", pady=(8, 0))

        session.subscribe(self._render)

    def _add_state(self, parent, column: int, title: str):
        ttk.Label(parent, text=title, style="Card.Dim.TLabel").grid(
            row=0, column=column, sticky="w", padx=(0, 48)
        )
        value = ttk.Label(parent, style="Card.Heading.TLabel")
        value.grid(row=1, column=column, sticky="w", padx=(0, 48))
        return value

    def _render(self):
        session = self.session
        flags = session.info.values["factory_cmdline"] if session.info else None
        readable = bool(flags and flags["ok"])

        running = setting = "Reading..." if session.busy and session.in_diag else "Unknown"
        if session.info:
            running = session.info.selinux_running.capitalize() or "Unknown"
            setting = "Unknown"
        if readable:
            setting = "Permissive" if flags["kcpermissive"] else "Enforcing"
        for label, state in (
            (self.running_label, running),
            (self.setting_label, setting),
        ):
            label.configure(
                text=state, foreground=STATE_COLORS.get(state, styles.FG_DIM)
            )

        if not session.in_diag:
            self._error = ""
            self.diag_notice.set_text(
                f"Requires Diag mode. Current state: {session.mode_name}. "
                "Switch modes in the Device tab."
            )
        set_visible(self.diag_notice, not session.in_diag)

        error = self._error or (session.info_error if session.in_diag else "")
        if session.info and not readable:
            error = error or "Could not read the SELinux setting from the device."
        self.error_label.configure(text=error)
        if error:
            self.error_label.pack(fill="x", pady=(8, 0), before=self.buttons)
        else:
            self.error_label.pack_forget()

        # Offer only changes that would do something. Restoring also clears the
        # other factory flags, so it stays available while any of them is set.
        ready = session.in_diag and not session.busy
        set_enabled(self.permissive_btn, ready and readable and setting != "Permissive")
        set_enabled(
            self.enforcing_btn,
            ready and readable and flags["flags"] != diag.FACTORY_CLEAR,
        )
        set_enabled(self.refresh_btn, ready)

        needs_reboot = (
            running in STATE_COLORS and setting in STATE_COLORS and running != setting
        )
        set_visible(self.reboot_notice, needs_reboot)
        set_enabled(self.reboot_btn, ready)

    def _change(self, name: str, flags: int):
        message = f"SELinux will be {name} after the next reboot.\n\nContinue?"
        risky = not self.session.info.values["all_ok"]
        if risky:
            message = (
                "Some values could not be read from this device, so writing to it now "
                "is not recommended.\n\n" + message
            )
        if not messagebox.askyesno(
            "Change SELinux",
            message,
            icon="warning",
            default="no" if risky else "yes",
        ):
            return

        def _work():
            if not diag.set_factory_flag(flags):
                return False, None
            try:
                return True, read_diag_info()
            except Exception:
                return True, None

        self._error = ""
        self.session.run(
            f"Setting SELinux to {name}",
            _work,
            lambda result: self._on_changed(name, *result),
            lambda message: self._on_failed(name, message),
            unsafe_to_close=True,
        )

    def _on_changed(self, name: str, ok: bool, info):
        if not ok:
            self._on_failed(name, "the device rejected the change.")
        elif info:
            self.session.set_info(info, f"SELinux set to {name}", "ok")
        else:
            self.session.set_info(
                None, "The change was saved but could not be read back. Try Refresh.", "warn"
            )

    def _on_failed(self, name: str, message: str):
        self._error = f"Could not set SELinux to {name}: {message}"
        self.session.set_status("SELinux change failed", "err")
