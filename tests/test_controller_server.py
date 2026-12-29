"""Tests over real sockets, including a stand-in for the remote's kernel devices."""

import asyncio
import contextlib
import json
import os
import socket
import time

import numpy as np
import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from wiimagine.controller.live import Live, find_remote, input_nodes
from wiimagine.controller.report import encode, factory_bytes
from wiimagine.controller.server import Server, options
from wiimagine.controller.session import Recorder
from wiimagine.controller.sources import Simulated


@contextlib.asynccontextmanager
async def running(source, recorder=None):
    server = Server(source, recorder=recorder)
    port = asyncio.get_running_loop().create_future()
    task = asyncio.create_task(server.run(0, port.set_result))
    try:
        await asyncio.wait({port, task}, return_when=asyncio.FIRST_COMPLETED)
        yield server, f"ws://127.0.0.1:{port.result()}"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def until(client, kind, **fields):
    """Read messages until one matches."""
    async with asyncio.timeout(5):
        while True:
            message = json.loads(await client.recv())
            if message["type"] == kind and all(message[k] == v for k, v in fields.items()):
                return message


def test_simulated_run_end_to_end(tmp_path):
    async def go():
        recorder = Recorder(tmp_path, source="simulated")
        async with running(Simulated(), recorder) as (server, url), connect(url) as client:
            assert json.loads(await client.recv()) == {
                "type": "hello", "version": 1, "source": "simulated", "tracker": "physical"}
            assert json.loads(await client.recv())["type"] == "status"
            await client.send("not json")
            await client.send('{"type": "future"}')
            await client.send('{"type": "rumble", "ms": 80}')
            await client.send('{"type": "event", "name": "target_hit", "data": {"target": 1}}')
            await client.send('{"type": "ping", "id": 7}')
            pong = await until(client, "pong", id=7)
            assert abs(time.monotonic() - pong["t"]) < 0.5
            await until(client, "status", calibrated=True, connected=True)
            await client.send('{"type": "center"}')
            await until(client, "centered")
            rows = [await until(client, "pose") for _ in range(180)]
            steps = np.diff([r["seq"] for r in rows])
            assert (steps == 1).mean() > 0.95
            np.testing.assert_allclose(np.linalg.norm([r["rotation"] for r in rows], axis=1), 1, atol=1e-4)
            assert np.ptp([r["position"][0] for r in rows]) > 0.1  # the first sweep
            assert set(rows[0]) == {"type", "seq", "t", "position", "rotation", "gyro", "acc", "buttons"}
        recorder.close()
        [path] = tmp_path.glob("*.jsonl")
        assert '"name":"target_hit","data":{"target":1}' in path.read_text()

    asyncio.run(go())


def test_origins():
    async def go():
        async with running(Simulated()) as (_, url):
            for origin in ("http://localhost:5173", "http://127.0.0.1:8080", "http://localhost", None):
                async with connect(url, origin=origin) as client:
                    await until(client, "hello")
            for origin in ("https://example.com", "http://localhost.example.com", "null",
                           "http://localhost:80@example.com"):
                with pytest.raises(InvalidStatus) as error:
                    async with connect(url, origin=origin):
                        pass
                assert error.value.response.status_code == 403

    asyncio.run(go())


def test_stalled_client_gets_fresh_poses_and_delays_nobody():
    async def go():
        async with running(Simulated()) as (server, url):
            # A bare socket that finishes the handshake, then stops reading.
            host, port = url.removeprefix("ws://").split(":")
            reader, writer = await asyncio.open_connection(host, int(port))
            writer.write((f"GET / HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
                          "Connection: Upgrade\r\nSec-WebSocket-Key: AAAAAAAAAAAAAAAAAAAAAA==\r\n"
                          "Sec-WebSocket-Version: 13\r\n\r\n").encode())
            await reader.readuntil(b"\r\n\r\n")
            async with connect(url) as client:
                rows = [await until(client, "pose") for _ in range(100)]
            assert rows[-1]["seq"] - rows[0]["seq"] < 105
            waiting = await reader.read(1 << 20)
            assert waiting.count(b'"pose"') < 40  # about 0.25 s, not the full second
            writer.close()

    asyncio.run(go())


class FakeRemote:
    """Sysfs, event nodes and a packet socket in place of hidraw."""

    def __init__(self, tmp_path):
        self.folder = tmp_path / "devices" / "0005:057E:0306.0001"
        self.dev, self.sys = tmp_path / "dev", tmp_path / "hidraw"
        self.dev.mkdir()
        for i, name in enumerate(("", " Accelerometer", " Motion Plus", " IR")):
            node = self.folder / "input" / f"input{i}" / f"event{i}"
            node.mkdir(parents=True)
            (node.parent / "name").write_text(f"Nintendo Wii Remote{name}\n")
            (self.dev / f"event{i}").touch()
        (self.sys / "hidraw3").mkdir(parents=True)
        (self.sys / "hidraw3" / "device").symlink_to(self.folder)
        self.memory = dict(zip((0x000016, 0xA40020), factory_bytes()))
        self.plugged = asyncio.Event()

    def find(self):
        return find_remote(self.sys) if self.plugged.is_set() else None

    def open(self, path, flags, _real=os.open):
        if os.path.basename(path) != "hidraw3":
            return _real(path, flags)
        self.side, other = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.side.setblocking(False)
        other.setblocking(False)
        self.task = asyncio.create_task(self.play())
        return other.detach()

    async def play(self):
        """Send still reports and answer memory reads, after a reply meant for the kernel."""
        while True:
            self.side.send(encode((0, 0, 0), (0, 1, 0)))
            with contextlib.suppress(BlockingIOError):
                request = self.side.recv(64)
                assert request[0] == 0x17
                address, size = int.from_bytes(request[2:5], "big"), int.from_bytes(request[5:7], "big")
                self.side.send(bytes([0x21, 0, 0, 0x50, 0x00, 0xFA]) + bytes(16))
                data = self.memory.get(address)
                for i in range(0, size, 16):
                    part = data[i : i + 16] if data else b""
                    code = (len(part) - 1) << 4 if data else 0xF7
                    self.side.send(bytes([0x21, 0, 0, code]) + (address + i & 0xFFFF).to_bytes(2, "big")
                                   + part.ljust(16, b"\0"))
            await asyncio.sleep(0.01)

    def unplug(self):
        self.plugged.clear()
        self.task.cancel()
        self.side.close()


def test_live_connects_calibrates_and_reconnects(tmp_path, monkeypatch):
    async def go():
        fake = FakeRemote(tmp_path)
        monkeypatch.setattr("wiimagine.controller.live.os.open", fake.open)
        live = Live(fake.find, fake.dev, poll=0.05)
        async with running(live) as (server, url), connect(url) as client:
            status = await until(client, "status", connected=False)
            assert "Press any button" in status["message"]
            fake.plugged.set()
            await until(client, "status", connected=True, calibrated=False)
            await until(client, "status", connected=True, calibrated=True, message="")
            assert len(live.remote.fds) == 4  # hidraw, rumble, accelerometer, gyro
            live.rumble(80)  # the stand-in is not a real input device; must not raise
            fake.unplug()
            status = await until(client, "status", connected=False)
            assert "reconnect" in status["message"]
            del fake.memory[0xA40020]  # this time the gyro calibration cannot be read
            fake.plugged.set()
            await until(client, "status", connected=True, calibrated=True,
                        message="Using typical gyro calibration")
            fake.unplug()
            await until(client, "status", connected=False)

    asyncio.run(go())


def test_options(tmp_path, capsys):
    assert options([]).record.name == "recordings"
    assert options(["--no-record"]).record is None
    assert options(["--source", "simulated"]).record is None
    for bad in (["--source", "replay"], ["--source", "replay", str(tmp_path / "none")], ["--source", "tv"]):
        with pytest.raises(SystemExit):
            options(bad)
