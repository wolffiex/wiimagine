"""Read a real Wii Remote Plus through hidraw while Linux's hid-wiimote drives it.

Holding the driver's Accelerometer and Motion Plus input devices open makes it
start the gyro and choose report 0x35. This code never starts the gyro itself.
"""

import asyncio
import fcntl
import os
import re
import struct
import time
from pathlib import Path

from .report import has_gyro

REMOTE = re.compile(r":057E:(0306|0330)\.", re.IGNORECASE)
HELD = ("Accelerometer", "Motion Plus")
EEPROM, REGISTERS = 0x00, 0x04
READ_MEMORY, MEMORY_REPLY = 0x17, 0x21
EVIOCSFF, EV_FF, FF_RUMBLE = 0x40304580, 0x15, 0x50


def find_remote(root=Path("/sys/class/hidraw")):
    """Return (name, device folder) of the first Wii Remote, or None."""
    for entry in sorted(root.glob("hidraw*")):
        device = (entry / "device").resolve()
        if REMOTE.search(str(device)):
            return entry.name, device
    return None


def input_nodes(device: Path) -> dict[str, str]:
    """Map the driver's input device names to event node names."""
    nodes = {}
    for event in device.glob("input/input*/event*"):
        try:
            nodes[(event.parent / "name").read_text().strip()] = event.name
        except OSError:
            pass  # it vanished while we looked
    return nodes


class Remote:
    """One connection, from finding the device to losing it."""

    def __init__(self, hidraw, device, dev=Path("/dev")):
        self.hidraw, self.device, self.dev = hidraw, device, dev
        self.fds = {}
        self.ready = False
        self.reading = None  # (next address, bytes still wanted, data, future)
        self.gyro_started = asyncio.Event()
        self.lost = asyncio.get_running_loop().create_future()

    def open(self, node):
        if node not in self.fds:
            self.fds[node] = os.open(self.dev / node, os.O_RDWR | os.O_NONBLOCK)
        return self.fds[node]

    async def play(self, session):
        """Feed the session until the remote disconnects."""
        loop = asyncio.get_running_loop()
        setup = None
        try:
            self.fd = self.open(self.hidraw)
            loop.add_reader(self.fd, self._readable, session)
            setup = asyncio.create_task(self._set_up(session))
            await asyncio.wait({setup, self.lost}, return_when=asyncio.FIRST_COMPLETED)
            if setup.done():
                setup.result()
            await self.lost
        finally:
            if setup:
                setup.cancel()
            if self.hidraw in self.fds:
                loop.remove_reader(self.fd)
            for fd in self.fds.values():
                os.close(fd)
            self.fds.clear()

    def _readable(self, session):
        try:
            while raw := os.read(self.fd, 64):
                t_ns = time.monotonic_ns()
                if raw[0] == MEMORY_REPLY:
                    self._memory_reply(raw)
                elif self.ready:
                    session.report(t_ns, raw)
                elif has_gyro(raw):
                    self.gyro_started.set()
            raise OSError("closed")
        except BlockingIOError:
            pass
        except Exception as error:  # hand it to play(), which is waiting on `lost`
            asyncio.get_running_loop().remove_reader(self.fd)
            if not self.lost.done():
                self.lost.set_exception(error)

    async def _set_up(self, session):
        session.set_status(True, False, "Starting the gyro")
        # The driver can take several seconds to notice the gyro and add its device.
        deadline = time.monotonic() + 12
        held = set()
        while not self.gyro_started.is_set():
            late = time.monotonic() > deadline
            for name, node in input_nodes(self.device).items():
                try:
                    if name.endswith(HELD):
                        self.open(node)
                        held.add(name)
                    elif name == "Nintendo Wii Remote":
                        self.open(node)
                        self.rumble_node = node
                except PermissionError:  # normal for a moment, until udev sets the group
                    if late:
                        raise
            if late:
                session.set_status(True, False, "The gyro has not started. Is this a Wii Remote Plus?"
                                   if len(held) < 2 else "The gyro has not started")
            await asyncio.sleep(0.1)
        acc = await self.read_memory(EEPROM, 0x000016, 20)
        gyro = await self.read_memory(REGISTERS, 0xA40020, 32)
        session.connect(time.monotonic_ns(), acc, gyro)
        self.ready = True

    async def read_memory(self, space, address, size, tries=3):
        """Return the bytes, or b"" if the remote will not give them."""
        request = bytes([READ_MEMORY, space]) + address.to_bytes(3, "big") + size.to_bytes(2, "big")
        for _ in range(tries):
            done = asyncio.get_running_loop().create_future()
            self.reading = (address & 0xFFFF, size, b"", done)
            os.write(self.fd, request)
            try:
                if data := await asyncio.wait_for(done, 1):
                    return data
            except TimeoutError:
                pass
            finally:
                self.reading = None
        return b""

    def _memory_reply(self, raw):
        """Bytes: ID, 2 buttons, size-1 and error nibbles, 2 address, 16 data."""
        if not self.reading or len(raw) < 22:
            return
        address, wanted, data, done = self.reading
        if int.from_bytes(raw[4:6], "big") != address or done.done():
            return  # an answer to the kernel driver
        if raw[3] & 0x0F:
            done.set_result(b"")
            return
        part = raw[6 : 6 + min((raw[3] >> 4) + 1, wanted)]
        data += part
        self.reading = (address + len(part), wanted - len(part), data, done)
        if wanted == len(part):
            done.set_result(data)

    def rumble(self, ms):
        fd = self.fds.get(getattr(self, "rumble_node", None))
        if fd is None:
            return
        # struct ff_effect: type, id, direction, trigger (2), length, delay, strong, weak.
        old = getattr(self, "effect", -1)
        effect = bytearray(struct.pack("=HhHHHHHxxHH28x", FF_RUMBLE, old, 0, 0, 0, ms, 0, 0xFFFF, 0))
        try:
            fcntl.ioctl(fd, EVIOCSFF, effect)
            self.effect = struct.unpack_from("=h", effect, 2)[0]
            os.write(fd, struct.pack("llHHi", 0, 0, EV_FF, self.effect, 1))
        except OSError:
            pass  # disconnecting; the reader will report it


class Live:
    name = "live"

    def __init__(self, find=find_remote, dev=Path("/dev"), poll=0.5):
        self.find, self.dev, self.poll = find, dev, poll
        self.remote = None

    async def run(self, session):
        session.set_status(False, False, "Press any button on the Wii Remote")
        while True:
            if found := self.find():
                self.remote = Remote(*found, dev=self.dev)
                message = "Remote disconnected. Press any button to reconnect"
                try:
                    await self.remote.play(session)
                except PermissionError:
                    message = "No permission to read the Wii Remote. Run scripts/setup-host.sh"
                except OSError:
                    pass
                finally:
                    self.remote = None
                session.disconnect(time.monotonic_ns(), message)
            await asyncio.sleep(self.poll)

    def rumble(self, ms):
        if self.remote:
            self.remote.rumble(ms)
