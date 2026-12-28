"""Device tab: current mode, mode switching, and details read in Diag mode."""

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox

from . import styles
from .session import Mode
from .widgets import (
    Card,
    Notice,
    Page,
    TextArea,
    Tooltip,
    WrapLabel,
    set_enabled,
    set_visible,
)

FASTBOOT_EXIT_COMMANDS = "fastboot erase chkcode\nfastboot reboot"

GUIDE_STEPS = (
    "Enable USB Debugging on the device "
    "(Settings > Developer Options > USB Debugging).",
    "Connect the device via USB and authorize the debugging prompt.",
    "Click Detect Device to identify the current mode.",
    "Click Switch to Diag Mode. The device moves from ADB to CDROM to Diag.",
)

MODE_DETAILS = {
    Mode.DISCONNECTED: "No Kyocera device detected. Check USB connection.",
    Mode.ADB: "USB debugging authorized.",
    Mode.ADB_UNAUTHORIZED: "Accept the USB debugging prompt on the device, "
    "then detect it again.",
    Mode.CDROM: "Ready to switch to Diag mode.",
    Mode.DIAG: "Shell, SELinux and File Pull are available.",
}


def confirm_reboot(session):
    if messagebox.askyesno("Reboot", "Reboot the device?"):
        session.reboot()


class StepTracker(tk.Canvas):
    """Draws the ADB -> CDROM -> Diag path with the current step highlighted."""

    STEPS = ("ADB", "CDROM", "Diag")
    RADIUS = 7

    def __init__(self, parent):
        self._max_width, line_height = styles.text_size(75, 1)
        super().__init__(
            parent,
            bg=styles.BG_MID,
            highlightthickness=0,
            width=300,
            height=2 * self.RADIUS + line_height + 10,
        )
        self._current = None
        self._color = styles.ACCENT
        self.bind("<Configure>", lambda e: self._draw())

    def set_step(self, index, color):
        """Highlight a step by index, or none of them when index is None."""
        self._current = index
        self._color = color
        self._draw()

    def _draw(self):
        self.delete("all")
        r = self.RADIUS
        y = r + 2
        margin = styles.text_size(5, 1)[0]
        span = min(self.winfo_width(), self._max_width) - 2 * margin
        xs = [margin + span * i / (len(self.STEPS) - 1) for i in range(len(self.STEPS))]
        current = -1 if self._current is None else self._current

        for i in range(len(xs) - 1):
            color = styles.FG_DIM if i < current else styles.BORDER
            self.create_line(xs[i] + r + 6, y, xs[i + 1] - r - 6, y, fill=color, width=2)

        for i, (x, name) in enumerate(zip(xs, self.STEPS)):
            fill = outline = styles.FG_DIM  # Already passed
            text, font = styles.FG_DIM, styles.FONT_NORMAL
            if i == current:
                fill = outline = self._color
                text, font = styles.FG_PRIMARY, styles.FONT_BOLD
            elif i > current:
                fill, outline = styles.BG_MID, styles.FG_DISABLED
            self.create_oval(
                x - r, y - r, x + r, y + r, fill=fill, outline=outline, width=2
            )
            self.create_text(x, y + r + 5, text=name, fill=text, font=font, anchor="n")


class InfoTable(TextArea):
    """Label and value rows. Values stay selectable so they can be copied."""

    INSET = 12

    def __init__(self, parent):
        super().__init__(parent, font=styles.FONT_NORMAL, padx=0, pady=0)
        self.add_tag("row", lmargin1=self.INSET, spacing1=5, spacing3=5)
        self.add_tag("shaded", background=styles.BG_MID)
        self.add_tag("label", foreground=styles.FG_DIM)
        self.add_tag("ok", foreground=styles.SUCCESS)
        self.add_tag("err", foreground=styles.ERROR)

    def show_message(self, text: str, kind: str = "label"):
        self.clear()
        self.write(text, "row", kind)

    def show_rows(self, summary: str, kind: str, rows: list):
        """Show a summary line, then (label, value or None if unreadable) rows."""
        font = tkfont.Font(font=styles.FONT_NORMAL)
        column = self.INSET + max(font.measure(label) for label, _ in rows) + 24
        self.text.configure(tabs=(column,))
        self.add_tag("value", lmargin2=column)

        self.show_message(summary + "\n", kind)
        for i, (label, value) in enumerate(rows):
            shade = ("shaded",) if i % 2 else ()
            self.write(f"{label}\t", "row", "label", *shade)
            if value is None:
                self.write("Could not read\n", "row", "value", "err", *shade)
            else:
                self.write(f"{value}\n", "row", "value", *shade)


class DeviceTab(Page):
    def __init__(self, parent, session):
        super().__init__(parent)
        self.session = session
        self._shown_info = None
        self._build_status_card()

        # Below the status card, only one of these shows at a time
        self.fastboot_notice = self.add(self._build_fastboot_notice())
        self.guide_card = self.add(self._build_guide())
        self.info_card = self.add(self._build_info_card(), expand=True)

        session.subscribe(self._render)

    def _build_status_card(self):
        card = self.add(Card(self.content))
        body = card.body

        self.mode_label = ttk.Label(body, style="Card.Heading.TLabel")
        self.mode_label.grid(row=0, sticky="w")
        self.detail_label = WrapLabel(body, style="Card.TLabel")
        self.detail_label.grid(row=1, sticky="ew", pady=(2, 10))
        self.tracker = StepTracker(body)
        self.tracker.grid(row=2, sticky="ew")

        buttons = ttk.Frame(body, style="Card.TFrame")
        buttons.grid(row=3, sticky="ew", pady=(10, 0))
        self.detect_btn = ttk.Button(
            buttons,
            text="Detect Device",
            style="Accent.TButton",
            command=self.session.detect,
        )
        self.switch_btn = ttk.Button(
            buttons,
            text="Switch to Diag Mode",
            style="Accent.TButton",
            command=self.session.switch_to_diag,
        )
        self.adb_btn = ttk.Button(
            buttons, text="Switch to ADB Mode", command=self._explain_adb_switch
        )
        self.reboot_btn = ttk.Button(
            buttons, text="Reboot Device", command=lambda: confirm_reboot(self.session)
        )
        for column, button in enumerate(
            (self.detect_btn, self.switch_btn, self.adb_btn, self.reboot_btn)
        ):
            button.grid(row=0, column=column, padx=(0, 8))

        # Fastboot sits alone on the right: leaving it needs extra commands
        buttons.columnconfigure(4, weight=1)
        self.fastboot_btn = ttk.Button(
            buttons,
            text="Reboot to Fastboot",
            style="Danger.TButton",
            command=self._confirm_fastboot,
        )
        self.fastboot_btn.grid(row=0, column=4, sticky="e")
        self.fastboot_tip = Tooltip(self.fastboot_btn)

        self.tested_note = WrapLabel(
            body,
            text="Diag switching has only been tested on E4610 and E4810 devices.",
            style="Card.TLabel",
            foreground=styles.WARNING,
        )
        self.tested_note.grid(row=4, sticky="ew", pady=(8, 0))

    def _build_fastboot_notice(self):
        notice = Notice(
            self.content,
            "Your device is booting to fastboot. It will NOT boot normally again "
            f"until you run:\n\n{FASTBOOT_EXIT_COMMANDS}",
            styles.ERROR,
        )
        ttk.Button(
            notice.body,
            text="Copy commands",
            style="Small.TButton",
            command=self._copy_fastboot_commands,
        ).pack(anchor="w", pady=(8, 0))
        return notice

    def _build_guide(self):
        card = Card(self.content, "Getting started")
        for number, step in enumerate(GUIDE_STEPS, start=1):
            row = ttk.Frame(card.body, style="Card.TFrame")
            row.pack(fill="x", pady=2)
            ttk.Label(
                row, text=str(number), style="Card.TLabel", foreground=styles.ACCENT
            ).pack(side="left", anchor="n", padx=(0, 10))
            WrapLabel(row, text=step, style="Card.TLabel").pack(
                side="left", fill="x", expand=True
            )
        return card

    def _build_info_card(self):
        card = Card(self.content, "Device info")
        self.refresh_btn = ttk.Button(
            card.header,
            text="Refresh",
            style="Small.TButton",
            command=self.session.refresh_info,
        )
        self.refresh_btn.pack(side="right")
        self.info_table = InfoTable(card.body)
        self.info_table.pack(fill="both", expand=True)
        return card

    # -- Rendering -----------------------------------------------------------

    def _render(self):
        session = self.session
        mode = session.mode
        idle = not session.busy
        connected = mode != Mode.DISCONNECTED
        authorized = connected and mode != Mode.ADB_UNAUTHORIZED

        title = session.mode_name
        if session.model:
            title += f"  ·  {session.model}"
        self.mode_label.configure(text=title, foreground=session.mode_color)
        text, kind = session.detail or (MODE_DETAILS[mode], "")
        self.detail_label.configure(text=text, foreground=styles.KIND_COLORS[kind])

        steps = {
            Mode.ADB: 0,
            Mode.ADB_UNAUTHORIZED: 0,
            Mode.CDROM: 1,
            Mode.DIAG: 2,
        }
        self.tracker.set_step(steps.get(mode), session.mode_color)

        can_switch = mode in (Mode.ADB, Mode.CDROM)
        set_visible(self.detect_btn, not authorized)
        set_visible(self.switch_btn, can_switch)
        set_visible(self.tested_note, can_switch)
        set_visible(self.adb_btn, session.in_diag)
        set_visible(self.reboot_btn, mode in (Mode.ADB, Mode.DIAG))
        set_visible(self.fastboot_btn, authorized)
        for button in (self.detect_btn, self.switch_btn, self.adb_btn, self.reboot_btn):
            set_enabled(button, idle)
        set_enabled(self.fastboot_btn, idle and session.in_diag)
        self.fastboot_tip.text = "" if session.in_diag else "Switch to Diag mode first"

        set_visible(self.fastboot_notice, session.in_fastboot)
        set_visible(self.guide_card, not authorized and not session.in_fastboot)
        set_visible(self.info_card, session.in_diag)
        set_enabled(self.refresh_btn, idle)
        self._render_info()

    def _render_info(self):
        session = self.session
        if session.info is None:
            if session.info_error:
                self.info_table.show_message(
                    f"Could not read the device: {session.info_error}", "err"
                )
            else:
                self.info_table.show_message("Reading device info...")
        elif session.info is not self._shown_info:
            self._show_values(session.info.values)
        self._shown_info = session.info

    def _show_values(self, values: dict):
        def _text(result):
            if not result["ok"]:
                return None
            return result["value"] + (" (cut short)" if result.get("truncated") else "")

        reset = values["reset_status"]
        flags = values["factory_cmdline"]

        def _flag(name):
            return ("On" if flags[name] else "Off") if flags["ok"] else None

        rows = [
            ("Build ID", _text(values["build_id"])),
            ("Product model", _text(values["product"])),
            ("Factory mode", _flag("kcfactory")),
            ("Factory mount", _flag("kcmount")),
            ("SELinux permissive", _flag("kcpermissive")),
            ("Factory flags", f"{flags['flags']:#010x}" if flags["ok"] else None),
            ("Reset status", str(reset["dnand_status"]) if reset["ok"] else None),
            ("Reset data", f"{reset['reset_data']:#010x}" if reset["ok"] else None),
        ]
        if values["all_ok"]:
            self.info_table.show_rows("Everything read successfully", "ok", rows)
        else:
            self.info_table.show_rows(
                "Some values could not be read. Do not write anything to the device, "
                "including SELinux changes.",
                "err",
                rows,
            )

    # -- Actions -------------------------------------------------------------

    def _explain_adb_switch(self):
        messagebox.showinfo(
            "Switch to ADB Mode",
            "Open your Notifications and select the USB mode notification.\n\n"
            'Select "Charge only" to switch back to regular ADB mode, '
            "then click Detect.",
        )

    def _confirm_fastboot(self):
        if messagebox.askyesno(
            "Reboot to Fastboot",
            "This will reboot your device into fastboot mode.\n\n"
            "To boot back into normal mode once finished, run:\n"
            "  fastboot erase chkcode\n"
            "  fastboot reboot\n\n"
            "Continue?",
            icon="warning",
            default="no",
        ):
            self.session.reboot_to_fastboot()

    def _copy_fastboot_commands(self):
        self.clipboard_clear()
        self.clipboard_append(FASTBOOT_EXIT_COMMANDS)
        self.session.set_status("Fastboot commands copied")
