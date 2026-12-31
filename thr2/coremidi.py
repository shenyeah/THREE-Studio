"""THR-II MIDI transport for macOS via RtMidi's CoreMIDI backend."""

import queue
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
        self.messages = queue.Queue()
        try:
            self.source = rtmidi.MidiIn()
            self.sink = rtmidi.MidiOut()
            inputs, outputs = self.source.get_ports(), self.sink.get_ports()
            self.path = select_port(inputs, outputs)
            self.source.ignore_types(sysex=False)
            self.source.set_callback(self._receive)
            self.source.open_port(inputs.index(self.path))
            self.sink.open_port(outputs.index(self.path))
        except rtmidi.RtMidiError as err:
            self.close()
            raise DeviceNotFound(str(err)) from err

    def _receive(self, event, _data):
        message = bytes(event[0])
        if message.startswith(b"\xf0") and message.endswith(b"\xf7"):
            log.frame("RX", message, "usb")
            self.messages.put(message)

    def receive(self, timeout=None):
        try:
            return self.messages.get(timeout=timeout)
        except queue.Empty:
            return None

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
