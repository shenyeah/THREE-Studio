"""THR-II MIDI transport for macOS via RtMidi's CoreMIDI backend."""

import time
import re

import rtmidi

from . import log
from .device import DeviceNotFound

BLE_PORT_RE = re.compile(r"LE_THRII", re.I)


def _mode(via):
    """Map a transport request to the CoreMIDI port family to use.

    On macOS ``auto`` stays on USB (no silent switch to Bluetooth); only an explicit
    ``bluetooth`` request selects the LE_THRII BLE-MIDI port. ``ble`` is accepted as an alias.
    """
    if via in (None, "auto", "usb"):
        return "usb"
    if via in ("bluetooth", "ble"):
        return "bluetooth"
    raise ValueError(f"Unknown CoreMIDI transport {via!r}; use auto, usb or bluetooth.")


def select_port(inputs, outputs, via="usb"):
    """Only open a single unambiguous THR-II pair, never the default MIDI port.

    ``via="usb"`` (the default, also used by ``auto``) matches only the USB-style
    THR10II/THR30II CoreMIDI ports, as before. ``via="bluetooth"`` matches the macOS
    BLE-MIDI port whose name contains ``LE_THRII`` (macOS appends a non-ASCII suffix,
    so match the prefix rather than a hard-coded full name) and never falls back to USB.
    """
    mode = _mode(via)
    if mode == "bluetooth":
        matches = [name for name in inputs if BLE_PORT_RE.search(name) and name in outputs]
        if not matches:
            raise DeviceNotFound(
                "No LE_THRII Bluetooth MIDI port found on macOS. Turn on the amp, enable its Bluetooth "
                "(on THR10II Wireless press and hold USER MEMORY 4+5), connect LE_THRII in macOS "
                "Bluetooth, then try --via bluetooth again."
            )
        if len(matches) != 1 or inputs.count(matches[0]) != 1 or outputs.count(matches[0]) != 1:
            raise DeviceNotFound("Multiple LE_THRII Bluetooth MIDI ports found. Connect only one amp over Bluetooth.")
        return matches[0]
    matches = [name for name in inputs
               if re.search(r"\bTHR[- ]?(?:10|30)\s*II\b", name, re.I) and name in outputs]
    if not matches:
        raise DeviceNotFound("No THR-II CoreMIDI pair found. Check USB and amp power.")
    if len(matches) != 1 or outputs.count(matches[0]) != 1:
        raise DeviceNotFound("Multiple THR-II ports found. Connect only one amp.")
    return matches[0]


def detect(via="usb"):
    try:
        return select_port(rtmidi.MidiIn().get_ports(), rtmidi.MidiOut().get_ports(), via=via)
    except rtmidi.RtMidiError as err:
        raise DeviceNotFound(str(err)) from err


class CoreMidi:
    kind = "USB"

    def __init__(self, via: str = "usb"):
        mode = _mode(via)
        self.kind = "BLE" if mode == "bluetooth" else "USB"
        self._log_transport = self.kind.lower()
        self.source = None
        self.sink = None
        try:
            self.source = rtmidi.MidiIn()
            self.sink = rtmidi.MidiOut()
            inputs, outputs = self.source.get_ports(), self.sink.get_ports()
            self.path = select_port(inputs, outputs, via=mode)
            self.source.ignore_types(sysex=False)
            self.source.open_port(inputs.index(self.path))
            self.sink.open_port(outputs.index(self.path))
            self._next_check = time.monotonic() + 1
        except rtmidi.RtMidiError as err:
            self.close()
            raise DeviceNotFound(str(err)) from err
        except DeviceNotFound:
            self.close()
            raise

    def receive(self, timeout=None):
        # Consume RtMidi's native queue on the worker thread. A Python callback
        # would retain this transport after a failed handshake and race teardown.
        if time.monotonic() >= self._next_check:
            self._next_check = time.monotonic() + 1
            if not self.alive():
                raise OSError(f"THR-II {self.kind} MIDI disconnected")
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            try:
                event = self.source.get_message()
            except rtmidi.RtMidiError as err:
                raise OSError(str(err)) from err
            if event:
                message = bytes(event[0])
                if message.startswith(b"\xf0") and message.endswith(b"\xf7"):
                    log.frame("RX", message, self._log_transport)
                    return message
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                return None
            if not event:
                time.sleep(0.002 if remaining is None else min(remaining, 0.002))

    def write(self, data):
        log.frame("TX", data, self._log_transport)
        try:
            self.sink.send_message(list(data))
        except rtmidi.RtMidiError as err:
            raise OSError(str(err)) from err

    def alive(self):
        try:
            return all(port.is_port_open() and self.path in port.get_ports()
                       for port in (self.source, self.sink))
        except rtmidi.RtMidiError:
            return False

    def close(self):
        for port in (getattr(self, "source", None), getattr(self, "sink", None)):
            if port is not None:
                port.close_port()
