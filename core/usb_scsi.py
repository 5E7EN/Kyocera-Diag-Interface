"""Send a SCSI command to a USB drive directly, without an OS driver.

macOS has no equivalent of Linux's SG_IO for this, so the command is wrapped in
the USB Mass Storage "Bulk-Only Transport" protocol and sent through libusb:
command block out, data in, status in.
"""

import errno
import logging
import os
import struct
import time

import usb.core
import usb.util

logger = logging.getLogger("kdiag.usb_scsi")

MASS_STORAGE_CLASS = 0x08
BULK_ONLY_PROTOCOL = 0x50
TIMEOUT_MS = 5000
ATTEMPTS = 3
REQUEST_SENSE = bytes([0x03, 0, 0, 0, 18, 0])


def send_command(dev, cdb: bytes, data_length: int) -> bool:
    """Send a command that reads data_length bytes. Returns whether it was accepted.

    A device that disconnects after receiving the command counts as accepted,
    because switching USB mode makes it do exactly that. Raises RuntimeError with
    a message for the user when the command could not be sent at all.
    """
    interface, ep_out, ep_in = _find_interface(dev)
    logger.info(f"Mass storage interface {interface}, endpoints {ep_out:#x}/{ep_in:#x}")
    taken_over = _claim(dev, interface)

    accepted = False
    try:
        for _ in range(ATTEMPTS):
            status = _transfer(dev, ep_out, ep_in, cdb, data_length)
            accepted = status in (0, None)
            if accepted:
                break
            # The first command after a USB reset is often refused with a "unit
            # attention" notice. Asking for the reason clears it.
            _transfer(dev, ep_out, ep_in, REQUEST_SENSE, 18)
    finally:
        _release(dev, interface, give_back=taken_over and not accepted)
    return accepted


def _find_interface(dev) -> tuple:
    """Return (interface number, OUT endpoint address, IN endpoint address)."""
    for intf in dev.get_active_configuration():
        if (
            intf.bInterfaceClass != MASS_STORAGE_CLASS
            or intf.bInterfaceProtocol != BULK_ONLY_PROTOCOL
        ):
            continue
        out = into = None
        for ep in intf:
            if usb.util.endpoint_direction(ep.bEndpointAddress) == usb.util.ENDPOINT_IN:
                into = ep.bEndpointAddress
            else:
                out = ep.bEndpointAddress
        if out is not None and into is not None:
            return intf.bInterfaceNumber, out, into
    raise RuntimeError("The phone's CDROM interface was not found.")


def _claim(dev, interface: int) -> bool:
    """Claim the interface. Returns whether it had to be taken from macOS."""
    try:
        usb.util.claim_interface(dev, interface)
        logger.info("Claimed the CDROM; macOS was not using it")
        return False
    except usb.core.USBError as e:
        logger.info(f"macOS is using the CDROM ({e}); taking it over")

    # This makes macOS reconnect the whole device, so do it only when needed
    try:
        dev.detach_kernel_driver(interface)
    except (usb.core.USBError, NotImplementedError) as e:
        logger.error(f"Could not take over the CDROM: {e}")
        if os.geteuid() != 0:
            raise RuntimeError(
                "macOS only allows this for administrators. Start the app with sudo."
            ) from e
        raise RuntimeError(f"macOS would not release the CDROM ({e}).") from e

    error = None
    for _ in range(10):
        try:
            usb.util.claim_interface(dev, interface)
            logger.info("Took over the CDROM")
            return True
        except usb.core.USBError as e:
            error = e
            time.sleep(0.3)
    _release(dev, interface, give_back=True)
    raise RuntimeError(f"Could not use the CDROM after macOS released it ({error}).")


def _transfer(dev, ep_out: int, ep_in: int, cdb: bytes, data_length: int):
    """Send one command. Returns its status (0 is success), or None if the device
    received it but went away before answering."""
    tag = 0x4B434454
    from_device = 0x80
    command = struct.pack(
        "<4sIIBBB16s", b"USBC", tag, data_length, from_device, 0, len(cdb), cdb
    )
    try:
        dev.write(ep_out, command, TIMEOUT_MS)
    except usb.core.USBError as e:
        raise RuntimeError(f"Could not send the command to the CDROM ({e}).") from e
    logger.info("Command sent")

    # Data normally comes before the status, but a device may skip the data or
    # refuse it with a stall, so read until the status turns up
    status = b""
    try:
        for _ in range(3):
            try:
                reply = bytes(dev.read(ep_in, 512, TIMEOUT_MS))
            except usb.core.USBError as e:
                if e.errno != errno.EPIPE:
                    raise
                logger.info("No data; reading the status")
                dev.clear_halt(ep_in)
                continue
            logger.info(f"Received {len(reply)} bytes: {reply[:16].hex()}")
            if len(reply) == 13 and reply[:4] == b"USBS":
                status = reply
                break
    except usb.core.USBError as e:
        # The caller waits for Diag mode to appear, which is the real proof
        logger.info(f"The phone stopped answering, as expected when it switches: {e}")
        return None

    if not status:
        logger.warning("The phone never sent a status")
        return None
    logger.info(f"Command status: {status[12]}")
    return status[12]


def _release(dev, interface: int, give_back: bool):
    """Let go of the device, returning it to macOS if the switch didn't happen."""
    steps = [lambda: usb.util.release_interface(dev, interface)]
    if give_back:
        steps.append(lambda: dev.attach_kernel_driver(interface))
    steps.append(lambda: usb.util.dispose_resources(dev))
    for step in steps:
        try:
            step()
        except (usb.core.USBError, NotImplementedError) as e:
            logger.debug(f"While releasing the CDROM: {e}")
