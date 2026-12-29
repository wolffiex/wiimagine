#!/usr/bin/env python3
"""Wait for a Wii Remote in SYNC mode, then pair, trust and connect it.

Run this with sudo, then press the red SYNC button under the battery cover.

Two quirks need working around:
- Some remotes answer only a "limited" Bluetooth search, which BlueZ never sends.
  This script sends one with hcitool.
- Some third-party remotes freeze when BlueZ asks them to describe themselves.
  This script saves the standard description first, so BlueZ does not ask. It
  also needs RefreshDiscovery = false in /etc/bluetooth/main.conf, which
  setup-host.sh sets.

Only a device in SYNC mode that calls itself a Wii Remote is touched. Any saved
pairing for that remote is replaced, with a backup beside it. Bluetooth restarts
once, which briefly drops other connections.
"""

import configparser
import glob
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import time
from pathlib import Path

WAIT = 1800  # seconds to look for a remote
# Address and device class from btmon's inquiry results: older remotes, the -TR
# model, and a third-party remote that sends its class backwards.
FOUND = re.compile(r"Inquiry Result[^\n]*\n(?:[^\n]*\n)?\s+Address: ((?:[0-9A-F]{2}:){5}[0-9A-F]{2})[^\n]*\n(?:[^\n]*\n){0,3}?\s+Class: 0x(002504|000508|042500)")
PRODUCTS = {"Nintendo RVL-CNT-01": 0x0306, "Nintendo RVL-CNT-01-TR": 0x0330}
HID = "00001124-0000-1000-8000-00805f9b34fb"
# The Bluetooth service record of a Wii Remote, captured from an RVL-CNT-01.
RECORD = """
3601cc0900000a000100000900013503191124090004350d350619010009001135031900110900053503191002090006
350909656e09006a0901000900093508350619112409010009000d350f350d3506190100090013350319001109010025
134e696e74656e646f2052564c2d434e542d303109010125134e696e74656e646f2052564c2d434e542d303109010225
084e696e74656e646f090200090100090201090111090202080409020308330902042800090205280109020635df35dd
082225d905010905a1018510150026ff00750895010600ff090191008511950109019100851295020901910085139501
090191008514950109019100851595010901910085169515090191008517950609019100851895150901910085199501
09019100851a950109019100852095060901810085219515090181008522950409018100853095020901810085319505
090181008532950a09018100853395110901810085349515090181008535951509018100853695150901810085379515
09018100853d951509018100853e951509018100853f951509018100c009020735083506090409090100090208280009
0209280109020a280109020b09010009020c090c8009020d280009020e2800
"""
ESCAPES = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[\x01\x02\r]")


class Bluetooth:
    def __init__(self):
        self.master, slave = pty.openpty()
        self.process = subprocess.Popen(["bluetoothctl"], stdin=slave, stdout=slave, stderr=slave)
        os.close(slave)
        self.text = ""

    def say(self, command):
        os.write(self.master, (command + "\n").encode())

    def until(self, pattern, seconds):
        """Return the first match in new output, or None. Consumes what it reads."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            if match := re.search(pattern, self.text):
                self.text = self.text[match.end():]
                return match
            if select.select([self.master], [], [], min(left, 0.5))[0]:
                self.text += ESCAPES.sub("", os.read(self.master, 4096).decode(errors="replace"))
        return None


class Search:
    """Send limited searches and watch raw Bluetooth traffic for a remote."""

    def __init__(self):
        self.monitor = subprocess.Popen(["btmon"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.inquiry = None
        self.text = ""

    def poll(self, seconds):
        """Return the address of a possible remote, or None."""
        if self.inquiry is None or self.inquiry.poll() is not None:
            self.inquiry = subprocess.Popen(["hcitool", "inq", "--iac=liac", "--length=4", "--flush"],
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if select.select([self.monitor.stdout], [], [], seconds)[0]:
            self.text = (self.text + os.read(self.monitor.stdout.fileno(), 65536).decode(errors="replace"))[-20000:]
        if match := FOUND.search(self.text):
            self.text = ""
            return match[1]
        return None

    def pause(self):
        if self.inquiry and self.inquiry.poll() is None:
            self.inquiry.terminate()
        self.inquiry = None

    def stop(self):
        self.pause()
        self.monitor.terminate()


def remote_name(address):
    """Ask the device its name. Other gamepads can share a Wii Remote's class."""
    try:
        reply = subprocess.run(["hcitool", "name", address], capture_output=True, text=True, timeout=8)
    except subprocess.TimeoutExpired:
        return ""
    return reply.stdout.strip()


def adapter_folder():
    """Where BlueZ keeps what it knows for hci0, the adapter hcitool uses."""
    info = subprocess.run(["hciconfig", "hci0"], capture_output=True, text=True).stdout
    match = re.search(r"BD Address: (\S+)", info)
    folder = Path("/var/lib/bluetooth") / match[1] if match else None
    if not folder or not folder.is_dir():
        sys.exit("No Bluetooth adapter found")
    return folder


def edit(path, changes):
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".before-pairing"))
    ini = configparser.ConfigParser(interpolation=None)
    ini.optionxform = str
    ini.read(path)
    ini.remove_section("LinkKey")
    for section, values in changes.items():
        if not ini.has_section(section):
            ini.add_section(section)
        for key, value in values.items():
            ini.set(section, key, value)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    with path.open("w") as file:
        ini.write(file, space_around_delimiters=False)
    path.chmod(0o600)


def describe(address, name, adapter):
    """Give BlueZ the remote's description, and forget any old pairing."""
    # btmgmt only works from a terminal, and only while the radio is on.
    subprocess.run(["script", "-qc", f"btmgmt --index 0 unpair -t bredr {address}", "/dev/null"],
                   stdout=subprocess.DEVNULL, timeout=5)
    subprocess.run(["systemctl", "stop", "bluetooth"], check=True)
    try:
        edit(adapter / address / "info", {
            "General": {"Name": name, "SupportedTechnologies": "BR/EDR;",
                        "Trusted": "true", "Blocked": "false", "Services": HID + ";"},
            "DeviceID": {"Source": "2", "Vendor": str(0x057E), "Product": str(PRODUCTS[name]), "Version": "0"},
        })
        edit(adapter / "cache" / address, {
            "General": {"Name": name},
            "ServiceRecords": {"0x00010000": "".join(RECORD.split()).upper()},
        })
    finally:
        subprocess.run(["systemctl", "start", "bluetooth"], check=True)
    time.sleep(1.5)


def input_names():
    names = [Path(p).read_text().strip() for p in glob.glob("/sys/class/input/event*/device/name")]
    return [n for n in names if n.startswith("Nintendo")]


def call(address, end):
    """Pair and connect in one go. SYNC mode lasts 20 seconds, so keep trying."""
    shown = subprocess.run(["bluetoothctl", "show"], capture_output=True, text=True, timeout=5).stdout
    restore = "pairable on" if "Pairable: yes" in shown else "pairable off"
    bt, paired, last = Bluetooth(), False, None
    try:
        for command in ("agent on", "default-agent", "pairable on"):
            bt.say(command)
            time.sleep(0.4)
        while time.monotonic() < end:
            bt.text = ""
            bt.say(f"connect {address}" if paired else f"pair {address}")
            result = bt.until(r"Pairing successful|Connection successful|Failed to \w+: [^\n]*", 30)
            result = result[0] if result else "No reply from BlueZ"
            if result != last:
                print(result, flush=True)
            last = result
            if result == "Pairing successful":
                paired = True
            elif result == "Connection successful":
                time.sleep(3)
                print("\n".join(input_names()) or "Connected, but the driver did not start", flush=True)
                return bool(input_names())
            else:
                time.sleep(0.5)
        return False
    finally:
        for command in (restore, "quit"):
            bt.say(command)
            time.sleep(0.3)
        bt.process.terminate()


def main():
    if os.geteuid():
        sys.exit("Run this with sudo")
    if missing := [t for t in ("btmon", "hcitool", "hciconfig", "btmgmt", "script") if not shutil.which(t)]:
        sys.exit(f"Missing programs: {', '.join(missing)}")
    adapter = adapter_folder()
    end = time.monotonic() + WAIT
    search = Search()
    others = set()
    try:
        print("Press the red SYNC button now", flush=True)
        while True:
            if time.monotonic() > end:
                sys.exit("No remote found")
            address = search.poll(0.2)
            if not address or address in others:
                continue
            search.pause()
            name = remote_name(address)
            if name in PRODUCTS:
                break
            if name:
                print(f"Ignoring {name}, which is not a Wii Remote", flush=True)
                others.add(address)
    finally:
        search.stop()
    print(f"Found {name} at {address}. Restarting Bluetooth\n"
          "Press SYNC again if the lights stop", flush=True)
    describe(address, name, adapter)
    return 0 if call(address, end) else 1


if __name__ == "__main__":
    sys.exit(main())
