"""Serve controller messages to the game over a local WebSocket."""

import argparse
import asyncio
import json
import re
import signal
import socket
import time
from pathlib import Path

import numpy as np
from websockets.asyncio.server import broadcast, serve
from websockets.exceptions import ConnectionClosed

from ..trackers import TRACKERS
from .live import Live
from .session import Recorder, Session
from .sources import Replay, Simulated

# None allows programs that are not web pages.
ORIGINS = [None, re.compile(r"https?://(localhost|127\.0\.0\.1)(:\d+)?")]
SLOW = 0.25  # seconds without an answer before a client stops getting poses


class Server:
    def __init__(self, source, tracker="physical", recorder=None):
        self.source, self.tracker, self.recorder = source, tracker, recorder
        self.session = Session(TRACKERS[tracker](), self.send, recorder)
        self.clients = {}  # connection -> when its unanswered check was sent, or None

    def send(self, message):
        clients = self.clients
        if message["type"] == "status":
            print(message["message"] or "Ready", flush=True)
        if message["type"] == "pose":
            # Skip clients that are behind, so they get a fresh pose once they catch up.
            now = time.monotonic()
            clients = [c for c, asked in clients.items()
                       if (asked is None or now - asked < SLOW)
                       and c.transport.get_write_buffer_size() == 0]
        broadcast(clients, json.dumps(message, separators=(",", ":")))

    async def handle(self, client):
        # Small buffers keep old poses from queueing inside the kernel.
        client.transport.get_extra_info("socket").setsockopt(
            socket.SOL_SOCKET, socket.SO_SNDBUF, 8192)
        hello = {"type": "hello", "version": 1, "source": self.source.name, "tracker": self.tracker}
        broadcast([client], json.dumps(hello))
        broadcast([client], json.dumps(self.session.status))
        self.clients[client] = None
        checks = asyncio.create_task(self._check(client))
        try:
            async for text in client:
                self.receive(client, text)
        except ConnectionClosed:
            pass
        finally:
            checks.cancel()
            del self.clients[client]

    async def _check(self, client):
        """Keep asking whether the client still reads its messages."""
        try:
            while True:
                self.clients[client] = time.monotonic()
                await (await client.ping())
                self.clients[client] = None
                await asyncio.sleep(0.1)
        except ConnectionClosed:
            pass

    def receive(self, client, text):
        t_ns = time.monotonic_ns()
        try:
            message = json.loads(text)
        except ValueError:
            return
        if not isinstance(message, dict):
            return
        match message:
            case {"type": "center"}:
                self.session.center(t_ns)
            case {"type": "rumble", "ms": int() | float() as ms} if 0 < ms < float("inf"):
                self.source.rumble(max(1, min(int(ms), 2000)))
            case {"type": "ping"}:
                pong = {"type": "pong", "id": message.get("id"), "t": t_ns / 1e9}
                broadcast([client], json.dumps(pong))
            case {"type": "event", "name": str(name)}:
                self.session.event(t_ns, name, message.get("data"))

    async def run(self, port, ready=None):
        """Serve until cancelled. `ready` is called with the port in use."""
        async with serve(self.handle, "127.0.0.1", port, origins=ORIGINS, compression=None,
                         max_size=65536) as server:
            if ready:
                ready(server.sockets[0].getsockname()[1])
            await self.source.run(self.session)
            await asyncio.get_running_loop().create_future()  # a finished replay keeps serving


def options(argv=None):
    parser = argparse.ArgumentParser(description="Send Wii Remote poses to games on this computer")
    parser.add_argument("--source", nargs="+", default=["live"], metavar=("SOURCE", "FILE"),
                        help="live, simulated, or replay FILE")
    parser.add_argument("--loop", action="store_true", help="repeat a replay")
    parser.add_argument("--tracker", choices=TRACKERS, default="physical")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--record", type=Path, metavar="DIR",
                        help="where to save sessions (default: recordings, live only)")
    parser.add_argument("--no-record", action="store_true")
    args = parser.parse_args(argv)
    match args.source:
        case ["live"]:
            args.source = Live()
        case ["simulated"]:
            args.source = Simulated()
        case ["replay", path]:
            try:
                args.source = Replay(path, args.loop)
            except (OSError, ValueError) as error:
                parser.error(str(error))
        case _:
            parser.error("--source must be live, simulated, or replay FILE")
    if args.no_record:
        args.record = None
    elif args.record is None and args.source.name == "live":
        args.record = Path("recordings")
    return args


async def serve_until_stopped(server, port):
    task = asyncio.current_task()
    for name in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(name, task.cancel)
    try:
        await server.run(port, lambda port: print(f"Serving ws://127.0.0.1:{port}", flush=True))
    except asyncio.CancelledError:
        pass


def main():
    args = options()
    recorder = args.record and Recorder(args.record, source=args.source.name, tracker=args.tracker)
    server = Server(args.source, args.tracker, recorder)
    try:
        asyncio.run(serve_until_stopped(server, args.port))
    except OSError as error:
        raise SystemExit(f"Cannot serve on port {args.port}: {error.strerror}")
    finally:
        if recorder:
            recorder.close()
    if delays := server.session.delays:
        p50, p95, p99, worst = np.percentile(np.array(delays) / 1e6, [50, 95, 99, 100])
        print(f"Report to send, ms: median {p50:.2f}, 95% {p95:.2f}, 99% {p99:.2f}, worst {worst:.2f}")
