"""Kyocera Diag USB protocol: packet building, USB I/O, and high-level commands."""

import base64
import binascii
import errno
import logging
import os
import re
import secrets
import shlex
import struct
import time
from typing import Optional

import usb.core
import usb.util

from . import hdlc

logger = logging.getLogger("kdiag.diag")

# USB identifiers
KYOCERA_VID = 0x0482
PID_DIAG = 0x0A9D  # Diag mode
PID_CDROM = 0x0A8F  # CDROM mode
PID_CHARGE = 0x0A9B  # Regular "Charge only" mode

# Diag protocol constants
DIAG_SUBSYS_CMD_F = 0x4B
KDIAG_SUBSYS_ID = 0xFC

# Command codes
CMD_READ_BUILD_ID = 0x2040
CMD_READ_PRODUCT = 0x2041
CMD_SHELL_OUTPUT = 0x2081
CMD_READ_RESET_STATUS = 0x2061
CMD_READ_FACTORY_MODE = 0x20C1
CMD_WRITE_FACTORY_MODE = 0x20C0
CMD_REBOOT = 0x2012

# Factory mode flags
FACTORY_PERMISSIVE = 0x04
FACTORY_CLEAR = 0x00


def _header(cmd_code: int) -> bytes:
    """4-byte subsystem header."""
    return bytes(
        [
            DIAG_SUBSYS_CMD_F,
            KDIAG_SUBSYS_ID,
            cmd_code & 0xFF,
            (cmd_code >> 8) & 0xFF,
        ]
    )


def _transact(ep_out, ep_in, pkt: bytes, timeout: float = 2.0) -> Optional[bytes]:
    """Send HDLC-framed packet, return first matching response."""
    header = pkt[:4]
    ep_out.write(hdlc.encode(pkt))
    decoder = hdlc.StreamDecoder()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            raw = ep_in.read(16384, timeout=500)
        except usb.core.USBTimeoutError:
            continue
        for payload in decoder.feed(bytes(raw)):
            if payload[:4] == header:
                return payload
    return None


def find_device(vid: int = KYOCERA_VID, pid: int = PID_DIAG):
    """Find USB device by VID:PID, return (dev, iface, ep_out, ep_in) or Nones."""
    dev = usb.core.find(idVendor=vid, idProduct=pid)
    if not dev:
        return None, -1, None, None
    try:
        cfg = dev.get_active_configuration()
    except usb.core.USBError as e:
        logger.error(f"Cannot open USB device: {e}")
        return None, -1, None, None
    for intf in cfg:
        if intf.bInterfaceClass != 0xFF or intf.bInterfaceSubClass == 0x42:
            continue
        ep_out = usb.util.find_descriptor(
            intf,
            custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress)
            == usb.util.ENDPOINT_OUT,
        )
        ep_in = usb.util.find_descriptor(
            intf,
            custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress)
            == usb.util.ENDPOINT_IN,
        )
        if ep_out and ep_in:
            try:
                if dev.is_kernel_driver_active(intf.bInterfaceNumber):
                    dev.detach_kernel_driver(intf.bInterfaceNumber)
            except (usb.core.USBError, NotImplementedError):
                # is_kernel_driver_active / detach not supported on Windows
                pass
            return dev, intf.bInterfaceNumber, ep_out, ep_in
    return None, -1, None, None


# --- Read commands ---


def read_build_id(ep_out, ep_in) -> dict:
    payload = _transact(ep_out, ep_in, _header(CMD_READ_BUILD_ID))
    if not payload or len(payload) < 7:
        return {"ok": False, "raw": payload.hex() if payload else ""}
    overflow = struct.unpack_from("<H", payload, 4)[0]
    str_len = payload[6]
    value = payload[7 : 7 + str_len].rstrip(b"\x00").decode("ascii", errors="replace")
    return {"ok": True, "value": value, "truncated": overflow > 0}


def read_product_model(ep_out, ep_in) -> dict:
    payload = _transact(ep_out, ep_in, _header(CMD_READ_PRODUCT))
    if not payload or len(payload) < 6:
        return {"ok": False, "raw": payload.hex() if payload else ""}
    overflow = struct.unpack_from("<H", payload, 4)[0]
    value = payload[6:].rstrip(b"\x00").decode("ascii", errors="replace")
    return {"ok": True, "value": value, "truncated": overflow > 0}


def read_reset_status(ep_out, ep_in) -> dict:
    payload = _transact(ep_out, ep_in, _header(CMD_READ_RESET_STATUS))
    if not payload or len(payload) < 10:
        return {"ok": False, "raw": payload.hex() if payload else ""}
    dnand_status = struct.unpack_from("<h", payload, 4)[0]
    reset_data = struct.unpack_from("<I", payload, 6)[0]
    return {
        "ok": dnand_status == 0,
        "dnand_status": dnand_status,
        "reset_data": reset_data,
    }


def read_factory_cmdline(ep_out, ep_in) -> dict:
    payload = _transact(ep_out, ep_in, _header(CMD_READ_FACTORY_MODE))
    if not payload or len(payload) < 10:
        return {"ok": False, "raw": payload.hex() if payload else ""}
    dnand_status = struct.unpack_from("<H", payload, 4)[0]
    flags = struct.unpack_from("<I", payload, 6)[0]
    return {
        "ok": dnand_status == 0,
        "dnand_status": dnand_status,
        "flags": flags,
        "kcfactory": bool(flags & 0x1),
        "kcmount": bool(flags & 0x2),
        "kcpermissive": bool(flags & 0x4),
    }


# --- Persistent connection ---

_conn = None  # Cached (dev, iface, ep_out, ep_in)


def _get_connection(vid: int = KYOCERA_VID, pid: int = PID_DIAG):
    """Get or create a persistent USB connection to the diag device."""
    global _conn
    # Always close previous connection to avoid stale endpoints after re-enumeration
    if _conn is not None:
        _close_stale()

    dev, iface, ep_out, ep_in = find_device(vid, pid)
    if not dev:
        return None, -1, None, None
    try:
        usb.util.claim_interface(dev, iface)
    except usb.core.USBError as e:
        logger.error(f"Failed to claim interface: {e}")
        # Resetting here would disturb whichever program has the connection
        if e.errno in (errno.EACCES, errno.EBUSY):
            raise ConnectionError(
                "Another program is using the phone's Diag connection. "
                "Close it and try again."
            ) from e
        try:
            dev.reset()
            usb.util.claim_interface(dev, iface)
        except Exception:
            return None, -1, None, None
    _conn = (dev, iface, ep_out, ep_in)
    return dev, iface, ep_out, ep_in


def _close_stale():
    """Best-effort cleanup of a stale connection."""
    global _conn
    if _conn is None:
        return
    dev, iface, _, _ = _conn
    _conn = None
    try:
        usb.util.release_interface(dev, iface)
    except Exception:
        pass
    try:
        usb.util.dispose_resources(dev)
    except Exception:
        pass


def close_connection():
    """Release the persistent USB connection."""
    _close_stale()


def ensure_daemons() -> None:
    """Activate all other diag class daemons.

    A bunch of diag commands (like BlockDevIO) need kc_diag class to be
    active which only happens once this property is set.
    """
    dev, _, ep_out, ep_in = _get_connection()
    if not dev:
        raise ConnectionError("Diag device not found")
    _exec_shell(ep_out, ep_in, "setprop vendor.kc.diag.status start")
    time.sleep(2)


def reboot() -> bool:
    """Reboot the device."""
    dev, _, ep_out, _ = _get_connection()
    if not dev:
        raise ConnectionError("Diag device not found")
    try:
        # Fire and forget - device reboots before it can respond
        ep_out.write(hdlc.encode(_header(CMD_REBOOT)))
        return True
    except Exception:
        return True  # USB error after write likely means device already rebooting
    finally:
        usb.util.dispose_resources(dev)


# --- Shell execution ---

MAX_COMMAND_BYTES = 1023

# How the device sends output (measured on an E4810): each time the command writes
# something it sends one message with a fixed 1,024-byte block, however little was
# written. Only about 10 fit in its queue, and it drops the rest. So many small
# writes lose data (toybox's base64 writes line by line), while the same data in
# one large write is safe.
#
# The script therefore captures the output, then prints its size and first piece,
# each in a single write. If there is more, it saves the output to a temporary
# file, which exec_command requests piece by piece, repeating any that arrive
# short. Where no folder is writable, it sends the rest itself with pauses.
#
# {tag} marks our lines; the newline after {command} ends a trailing comment.
PIECE_BYTES = 4096  # Four messages, plus up to four for the markers around it
_CAPTURE_SCRIPT = (
    "set +U;o=$({command}\n);n=${{#o}};i=0;p=;umask 77;"
    f"[ $n -gt {PIECE_BYTES} ]&&"
    "for d in /data/local/tmp /data/system /cache /data/misc;do "
    'p=$d/{tag};print -rn -- "$o">$p&&break;rm -f $p;p=;done;'
    'print -r -- "{tag}:$n:$p";'
    'while [ $i -lt $n ];do print -r -- "{tag}@$i";'
    f'print -rn -- "${{{{o:$i:{PIECE_BYTES}}}}}";i=$((i+{PIECE_BYTES}));'
    '[ -n "$p" ]&&break;[ $i -lt $n ]&&{{ sleep 0.3||sleep 1;}};'
    'done;print -r -- "{tag}:end"'
)

_GAP_MARKER = "\n[... output missing here ...]\n"


class IncompleteOutput(RuntimeError):
    """Some of a command's output was lost. What did arrive is in .partial."""

    def __init__(self, received: int, expected: int, partial: str):
        super().__init__(
            f"Only {received:,} of {expected:,} bytes of output arrived from the device."
        )
        self.partial = partial


def exec_command(
    cmd: str, vid: int = KYOCERA_VID, pid: int = PID_DIAG, timeout_s: float = 10.0
) -> str:
    """Execute shell command via diag and return its complete stdout.

    timeout_s is how long the command may run before its output starts arriving.
    Trailing newlines are removed. Raises TimeoutError if the command does not
    finish in time, and IncompleteOutput if any of its output was lost.
    """
    tag = f"kd{secrets.token_hex(4)}"
    script = _CAPTURE_SCRIPT.format(command=cmd, tag=tag)
    overhead = len(script.encode()) - len(cmd.encode())
    if len(script.encode()) > MAX_COMMAND_BYTES:
        raise ValueError(
            f"Command too long ({len(cmd.encode())} bytes, "
            f"max {MAX_COMMAND_BYTES - overhead})"
        )

    dev, _, ep_out, ep_in = _get_connection(vid, pid)
    if not dev:
        raise ConnectionError("Diag device not found")
    raw, finished = _read_shell(ep_out, ep_in, script, timeout_s)

    # The path is deleted below, so accept only the file this script creates
    start = re.search(rf"{tag}:(\d+):((?:/[a-z/]+/{tag})?)\n".encode(), raw)
    if not start:
        if finished:
            raise RuntimeError(
                "The device could not run the command. "
                "Check for mistakes such as an unclosed quote."
            )
        raise TimeoutError(f"The command did not finish within {timeout_s:g} seconds.")

    expected = int(start.group(1))
    saved_path = start.group(2).decode()

    # Offset -> bytes, for the pieces that arrived whole
    pieces = {}
    body = raw[start.end() :].split(f"{tag}:end".encode())[0]
    for part in body.split(f"{tag}@".encode())[1:]:
        offset, _, piece = part.partition(b"\n")
        if offset.isdigit() and len(piece) == min(PIECE_BYTES, expected - int(offset)):
            pieces[int(offset)] = piece

    if saved_path:
        try:
            for offset in range(0, expected, PIECE_BYTES):
                if offset not in pieces:
                    size = min(PIECE_BYTES, expected - offset)
                    try:
                        # The output is text, so unlike a file it needs no base64
                        pieces[offset] = _read_exactly(
                            ep_out,
                            ep_in,
                            f"dd if={saved_path} bs={PIECE_BYTES} "
                            f"skip={offset // PIECE_BYTES} count=1 2>/dev/null",
                            size,
                        )
                    except RuntimeError as e:
                        logger.warning(f"exec_command: {e}")
                        break
        finally:
            try:
                _exec_shell(ep_out, ep_in, f"rm -f {saved_path}")
            except usb.core.USBError as e:
                logger.warning(f"Could not remove {saved_path}: {e}")

    return _join_pieces(pieces, expected)


def _join_pieces(pieces: dict, expected: int) -> str:
    """Join the pieces in order, or raise with every gap clearly marked."""
    if sum(map(len, pieces.values())) == expected:
        output = b"".join(pieces[offset] for offset in sorted(pieces))
        return output.decode("utf-8", errors="replace")

    parts = []
    for offset in range(0, expected, PIECE_BYTES):
        if offset in pieces:
            parts.append(pieces[offset].decode("utf-8", errors="replace"))
        elif not parts or parts[-1] != _GAP_MARKER:
            parts.append(_GAP_MARKER)
    received = sum(map(len, pieces.values()))
    raise IncompleteOutput(received, expected, "".join(parts))


def _decode_base64(encoded: bytes) -> bytes:
    """Decode base64, or return b"" if part of it is missing or damaged."""
    try:
        return base64.b64decode(encoded)
    except binascii.Error:
        return b""


# --- Probe ---


def probe(vid: int = KYOCERA_VID, pid: int = PID_DIAG) -> dict:
    """Read-only probe. Returns dict with all results."""
    dev, _, ep_out, ep_in = _get_connection(vid, pid)
    if not dev:
        raise ConnectionError("Diag device not found")
    results = {
        "build_id": read_build_id(ep_out, ep_in),
        "product": read_product_model(ep_out, ep_in),
        "reset_status": read_reset_status(ep_out, ep_in),
        "factory_cmdline": read_factory_cmdline(ep_out, ep_in),
    }
    results["all_ok"] = all(r["ok"] for r in results.values())
    return results


# --- SELinux ---


def set_factory_flag(flags: int, vid: int = KYOCERA_VID, pid: int = PID_DIAG) -> bool:
    """Write factory mode flag to DNAND ID 9."""
    dev, iface, ep_out, ep_in = _get_connection(vid, pid)
    if not dev:
        raise ConnectionError("Diag device not found")
    pkt = _header(CMD_WRITE_FACTORY_MODE) + struct.pack("<BBBB", flags, 0, 0, 0)
    payload = _transact(ep_out, ep_in, pkt, timeout=2.0)
    if payload and len(payload) >= 6:
        status = struct.unpack_from("<H", payload, 4)[0]
        return status == 0
    return False


# --- File pull ---

# Sent as base64 in one write, this takes five messages (see PIECE_BYTES). It is a
# multiple of 512 because block devices are read in sectors.
FILE_CHUNK_BYTES = 3072

# Old Androids have no base64. Their shell can still read raw bytes into an array
# of numbers ("0 255 13"), which takes up to four characters per byte.
FILE_CHUNK_BYTES_PLAIN = 1024

# Prints "base64" if the phone has it, then one line about a file: "missing",
# "folder", "denied", "other", "block <sectors>" or "file <size>". A partition has no file size, so ask the
# kernel: old Androids have no blockdev. Shell arithmetic is only 32-bit, so
# sectors are converted to bytes on this side.
_FILE_INFO_SCRIPT = (
    "f={path};whence -p base64 >/dev/null&&echo base64;"
    "if [ ! -e \"$f\" ];then echo missing;"
    "elif [ -d \"$f\" ];then echo folder;"
    "elif [ ! -r \"$f\" ];then echo denied;"
    "elif [ -b \"$f\" ];then "
    "n=$(realpath \"$f\"||readlink -f \"$f\"||print -r -- \"$f\");read s<\"/sys/class/block/${{n##*/}}/size\";"
    "echo block $s;"
    "elif [ -f \"$f\" ];then n=$(wc -c <\"$f\")||n=$(ls -l \"$f\");echo file $n;"
    "else echo other;fi"
)


def _file_info(ep_out, ep_in, remote_path: str) -> tuple:
    """Return (size in bytes, whether the device has base64) for a file or partition."""
    script = _FILE_INFO_SCRIPT.format(path=shlex.quote(remote_path))
    reply = _exec_shell(ep_out, ep_in, script).strip()
    has_base64 = reply.startswith("base64")
    kind, _, detail = reply.removeprefix("base64").strip().partition(" ")

    problems = {
        "missing": "there is no such file on the phone.",
        "folder": "it is a folder. Only single files can be pulled.",
        "denied": "the phone does not allow reading it.",
        "other": "it is not a regular file or a partition.",
    }
    if kind in problems:
        raise RuntimeError(problems[kind])

    if kind == "block" and detail.isdigit():
        return int(detail) * 512, has_base64
    # Either a plain number from wc, or an "ls -l" line, where the size is the
    # number just before the date
    size = re.search(r"^\s*(\d+)\s*$|\s(\d+)\s+\d{4}-\d\d-\d\d\s", detail)
    if kind == "file" and size:
        return int(size.group(1) or size.group(2)), has_base64
    raise RuntimeError("the phone did not report its size.")


def pull_file(
    remote_path: str,
    local_path: str,
    vid: int = KYOCERA_VID,
    pid: int = PID_DIAG,
    progress_cb=None,
) -> bool:
    """Pull a file via diag shell, piece by piece. progress_cb(offset, total) called per chunk."""
    dev, iface, ep_out, ep_in = _get_connection(vid, pid)
    if not dev:
        raise ConnectionError("Diag device not found")

    file_size, has_base64 = _file_info(ep_out, ep_in, remote_path)
    chunk_size = FILE_CHUNK_BYTES if has_base64 else FILE_CHUNK_BYTES_PLAIN

    # Write to a temporary name, so a failed pull never looks like a finished one
    # and never replaces an existing file
    partial_path = f"{local_path}.part"
    try:
        with open(partial_path, "wb") as f:
            offset = 0
            while offset < file_size:
                to_read = min(chunk_size, file_size - offset)
                chunk = _read_chunk(
                    ep_out, ep_in, remote_path, offset, to_read, chunk_size, has_base64
                )
                f.write(chunk)
                offset += to_read
                if progress_cb:
                    progress_cb(offset, file_size)
        os.replace(partial_path, local_path)
    except BaseException:
        if os.path.exists(partial_path):
            os.remove(partial_path)
        raise
    return True


def _read_chunk(
    ep_out,
    ep_in,
    remote_path: str,
    offset: int,
    to_read: int,
    chunk_size: int,
    has_base64: bool,
) -> bytes:
    """Read to_read bytes at offset, which must be a multiple of chunk_size."""
    # The last chunk needs no special case: dd stops at the end by itself
    dd = (
        f"dd if={shlex.quote(remote_path)} bs={chunk_size} "
        f"skip={offset // chunk_size} count=1 2>/dev/null"
    )
    # Either way, print it all in one write: see the notes above PIECE_BYTES
    if has_base64:
        cmd = f'b=$({dd}|base64);print -r -- "$b"'
        decode = _decode_base64
    else:
        # Ask for the exact number: Android 5's shell returns nothing at all when
        # fewer bytes are left than requested
        cmd = f'set +U;{dd}|{{ read -raN{to_read} a;print -r -- "${{a[*]}}";}}'
        decode = _decode_numbers
    try:
        # Cut to size in case the file has grown since
        return _read_exactly(
            ep_out, ep_in, cmd, to_read, lambda raw: decode(raw)[:to_read]
        )
    except RuntimeError as e:
        raise RuntimeError(f"{e} (at offset {offset:,})") from e


def _decode_numbers(text: bytes) -> bytes:
    """Decode b"0 255 13", or return b"" if part of it is damaged."""
    try:
        return bytes(int(number) for number in text.split())
    except ValueError:
        return b""


READ_ATTEMPTS = 4


def _read_exactly(ep_out, ep_in, cmd: str, size: int, decode=bytes) -> bytes:
    """Run a repeatable read command until decode(output) has the right size."""
    received = 0
    for attempt in range(1, READ_ATTEMPTS + 1):
        raw, _ = _read_shell(ep_out, ep_in, cmd, timeout_s=15.0)
        data = decode(raw)
        if len(data) == size:
            return data
        received = len(data)
        logger.debug(f"attempt {attempt}: {received} of {size} bytes from {cmd!r}")
    raise RuntimeError(
        f"Got {received:,} of {size:,} bytes after {READ_ATTEMPTS} attempts"
    )


def _exec_shell(ep_out, ep_in, cmd: str, timeout_s: float = 10.0) -> str:
    """Raw shell exec on already-claimed interface. For short output only."""
    raw, _ = _read_shell(ep_out, ep_in, cmd, timeout_s)
    return raw.decode("ascii", errors="replace")


def _read_shell(ep_out, ep_in, cmd: str, timeout_s: float) -> tuple:
    """Run a command and collect what arrives. Returns (output bytes, finished).

    timeout_s limits the wait for the first output. After that, reading goes on
    until the device says it is done, or goes quiet for 1.5 seconds.
    """
    pkt = _header(CMD_SHELL_OUTPUT) + cmd.encode() + b"\x00"
    header = pkt[:4]
    ep_out.write(hdlc.encode(pkt))

    decoder = hdlc.StreamDecoder()
    chunks = []
    finished = False
    consecutive_timeouts = 0
    deadline = time.monotonic() + timeout_s
    while not finished and (chunks or time.monotonic() < deadline):
        try:
            raw = ep_in.read(16384, timeout=500)
        except usb.core.USBTimeoutError:
            if chunks:
                consecutive_timeouts += 1
                if consecutive_timeouts >= 3:
                    break
            continue
        consecutive_timeouts = 0
        for payload in decoder.feed(bytes(raw)):
            # 4-byte header, 4 bytes we don't use, final flag, then the text
            if payload[:4] != header:
                continue
            if len(payload) < 9:
                finished = True
                break
            chunks.append(payload[9:].rstrip(b"\x00"))
            if payload[8]:
                finished = True
                break
    logger.debug(
        f"shell: {len(chunks)} messages, {sum(map(len, chunks))} bytes, "
        f"{decoder.bad_frames} bad frames, finished={finished}"
    )
    return b"".join(chunks), finished
