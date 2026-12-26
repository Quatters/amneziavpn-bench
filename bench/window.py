"""Control only the explicitly selected UTM guest's centered AmneziaVPN window."""

import argparse
import json
import os
import re
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from .plan import locations
from .records import ROOT
from .remote import SSH, check_bridge


class WindowError(RuntimeError):
    pass


def run(*cmd):
    return subprocess.check_output(cmd, text=True, timeout=60)


class Window:
    def __init__(self):
        uid = os.environ.get("BENCH_UTM_ID", "")
        if not re.fullmatch(r"[\da-fA-F]{8}(?:-[\da-fA-F]{4}){3}-[\da-fA-F]{12}", uid):
            raise WindowError("Set BENCH_UTM_ID to the UUID of the dedicated guest.")
        self.uid = uid.upper()

    def script(self, *actions):
        lines = ['tell application "UTM"', f'set lab to virtual machine id "{self.uid}"',
                 'if status of lab is not started then error "Guest unavailable"',
                 'set cfg to configuration of lab',
                 'set adapters to network interfaces of cfg',
                 'if (count of adapters) is not 1 then error "Expected one adapter"',
                 'if mode of item 1 of network interfaces of cfg is not bridged then error "Not bridged"',
                 *actions, 'end tell']
        return subprocess.check_output(["osascript"], input="\n".join(lines), text=True, timeout=20)

    def verify_guest(self):
        alias = os.environ.get("BENCH_VM", "awg-lab")
        nic = os.environ.get("BENCH_GUEST_NIC", "en0")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", alias):
            raise WindowError("Invalid SSH alias.")
        ssh = SSH + [alias]
        check_bridge(ssh)
        address = self.script("return address of item 1 of network interfaces of cfg").strip().lower()
        if not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", address):
            raise WindowError("Invalid UTM adapter.")
        if not run(*ssh, "/usr/sbin/sysctl", "-n", "hw.model").startswith("VirtualMac"):
            raise WindowError("Expected a VirtualMac.")
        if "ether " + address not in run(*ssh, "/sbin/ifconfig", nic).lower():
            raise WindowError("UTM and SSH destinations differ.")

    def screen(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "display.png"
            self.script(f'capture screen lab to POSIX file "{path}"')
            info = run("sips", "-g", "pixelWidth", "-g", "pixelHeight", path)
            width, height = [int(n) for n in re.findall(r"pixel(?:Width|Height): (\d+)", info)]
            if width < 780 or height < 1480:
                raise WindowError("Expected a Retina guest display.")
            self.left, self.top = (width - 780) // 2, (height - 1480) // 2
            run("sips", "-c", "1480", "780", path)
            return json.loads(run(ROOT / "data/labels", path))

    def click(self, x, y):
        if not (0 <= x < 390 and 0 <= y < 740):
            raise WindowError("Outside the app window.")
        self.script(f'input mouse click lab at {{{self.left + x*2},{self.top + y*2}}}', "delay 1.5")

    def search(self, text):
        if not re.fullmatch(r"[A-Za-z ]{1,32}", text):
            raise WindowError("Unexpected search text.")
        self.click(130, 98)
        self.script('input keystroke lab text "a" with modifiers {command}', "delay 0.2",
                    f'input keystroke lab text "{text}"', "delay 0.6")


def location_text(text):
    # Vision occasionally joins a small flag glyph to the country name.
    # Even English OCR can return Cyrillic lookalikes in short labels.
    name = text.rstrip(" >›").translate(str.maketrans("Мехісо", "Mexico"))
    return re.sub(r"^\S{1,2} ", "", name)


def home(labels):
    """Require the expected English main page; stop on overlays or unfamiliar text."""
    labels = [s for s in labels if s["text"] not in {">", "›", "→", "+", "v", "⌄"}
              and not (abs(s["y"] - 549) < 10 and s["x"] < 178 and len(s["text"]) <= 2)]

    def field(y):
        matches = [s["text"] for s in labels if abs(s["x"] - 195) < 35 and abs(s["y"] - y) < 12]
        if len(matches) != 1:
            raise WindowError("Main page is not clear. Inspect the guest.")
        return matches[0]

    if (len(labels) != 5 or "Split tunneling disabled" not in field(410)
            or "Amnezia Premium" not in field(501) or "AmneziaWG" not in field(596)):
        raise WindowError("Check the guest window, Premium, AmneziaWG and split tunneling.")
    status, name = field(191), location_text(field(549))
    if status not in ("Connect", "Connected") or name not in {r["location"] for r in locations()}:
        raise WindowError("Unexpected connection state or location.")
    return status, name


def chooser(labels):
    if not any("allowlists" in s["text"].lower() and abs(s["y"] - 150) < 8 for s in labels):
        raise WindowError("Expected the location chooser.")
    if any(re.search(r"error|warning|blocked|limit|try again|failed|restriction", s["text"], re.I)
           for s in labels):
        raise WindowError("Inspect the client message before continuing.")


def result(labels, name):
    chooser(labels)
    hits = [s for s in labels if 200 < s["y"] < 690 and 70 < s["x"] < 260
            and location_text(s["text"]) == name]
    if len(hits) != 1:
        raise WindowError("Missing or ambiguous search result.")
    return hits[0]["x"], hits[0]["y"]


def connect(window, name):
    if name == "USA":
        raise WindowError("Duplicate USA labels require manual selection.")
    window.verify_guest()
    state, current = home(window.screen())
    if state == "Connected" and current == name:
        return
    if state == "Connected":
        window.click(195, 191)
        if home(window.screen()) != ("Connect", current):
            raise WindowError("Cannot verify disconnect.")
    if current != name:
        window.click(198, 549)
        chooser(window.screen())
        window.search(re.split(r" \[|,", name)[0])
        window.click(*result(window.screen(), name))
        # The location confirmation temporarily covers the protocol label.
        time.sleep(6)
        if home(window.screen()) != ("Connect", name):
            raise WindowError("Selection mismatch. No connection attempted.")
    window.click(195, 191)
    # Allow the tunnel and guest resolver to settle before checking the UI.
    time.sleep(12)
    if home(window.screen()) != ("Connected", name):
        raise WindowError("Connection not confirmed. No automatic retry.")


if __name__ == "__main__":
    names = {r["id"]: r["location"] for r in locations()}
    parser = argparse.ArgumentParser(description="Select one Premium location in a dedicated UTM guest")
    parser.add_argument("location", choices=names)
    args = parser.parse_args()
    try:
        connect(Window(), names[args.location])
    except (WindowError, OSError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Stopped: {error}")
    print(f"Guest UI: Connected · AmneziaWG · {names[args.location]}")
