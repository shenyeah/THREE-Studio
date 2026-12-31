"""THR-II MIDI transport for macOS via RtMidi's CoreMIDI backend."""

import time
import re

import rtmidi

from . import log
from .device import DeviceNotFound


def select_port(inputs, outputs):
    """Only open a single unambiguous THR-II pair, never the default MIDI port."""
    matches = [name for name in inputs
               if re.search(r"\bTHR[- ]?(?:10|30)\s*II\b", name, re.I) and name in outputs]
    if not matches:
        raise DeviceNotFound("No THR-II CoreMIDI pair found. Check USB and amp power.")
    if len(matches) != 1 or outputs.count(matches[0]) != 1:
        raise DeviceNotFound("Multiple THR-II ports found. Connect only one amp.")
    return matches[0]


def detect():
    try:
        return select_port(rtmidi.MidiIn().get_ports(), rtmidi.MidiOut().get_ports())
    except rtmidi.RtMidiError as err:
        raise DeviceNotFound(str(err)) from err


class CoreMidi:
    kind = "USB"

    def __init__(self):
        try:
            self.source = rtmidi.MidiIn()
            self.sink = rtmidi.MidiOut()
            inputs, outputs = self.source.get_ports(), self.sink.get_ports()
            self.path = select_port(inputs, outputs)
            self.source.ignore_types(sysex=False)
            self.source.open_port(inputs.index(self.path))
            self.sink.open_port(outputs.index(self.path))
            self._next_check = time.monotonic() + 1
        except rtmidi.RtMidiError as err:
            self.close()
            raise DeviceNotFound(str(err)) from err

    def receive(self, timeout=None):
        # Consume RtMidi's native queue on the worker thread. A Python callback
        # would retain this transport after a failed handshake and race teardown.
        if time.monotonic() >= self._next_check:
            self._next_check = time.monotonic() + 1
            if not self.alive():
                raise OSError("THR-II USB MIDI disconnected")
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            try:
                event = self.source.get_message()
            except rtmidi.RtMidiError as err:
                raise OSError(str(err)) from err
            if event:
                message = bytes(event[0])
                if message.startswith(b"\xf0") and message.endswith(b"\xf7"):
                    log.frame("RX", message, "usb")
                    return message
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                return None
            if not event:
                time.sleep(0.002 if remaining is None else min(remaining, 0.002))

    def write(self, data):
        log.frame("TX", data, "usb")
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
