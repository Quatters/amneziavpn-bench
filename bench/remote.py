"""Host commands use a dedicated SSH alias and a fixed directory in the VM."""

import os
import re
import shlex
import subprocess
import sys
from ipaddress import IPv4Address
from pathlib import Path

from . import guest, report
from .records import ROOT

SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "StrictHostKeyChecking=yes"]
REMOTE = "amneziavpn-bench"
GUEST_PATH = f'export PATH="$HOME/{REMOTE}/.runtime/bin:$PATH"; '
RUNNER = ["bench/" + name for name in ("__init__.py", "guest.py", "plan.py", "records.py", "locations.csv")]


def check_bridge(ssh):
    """Catch Shared Network before a host-proxied baseline contaminates the report."""
    routers = []
    for prefix, variable in (([], "BENCH_HOST_NIC"), (ssh, "BENCH_GUEST_NIC")):
        nic = os.environ.get(variable, "en0")
        if not re.fullmatch(r"en[0-9]+", nic):
            raise SystemExit(f"Invalid physical interface in {variable}.")
        cmd = ["/usr/sbin/ipconfig", "getoption", nic, "router"]
        result = subprocess.run(prefix + cmd, capture_output=True, text=True)
        try:
            routers.append(IPv4Address(result.stdout.strip() if result.returncode == 0 else ""))
        except ValueError:
            raise SystemExit(f"Cannot verify DHCP router on {variable}={nic}.") from None
    if routers[0] != routers[1]:
        raise SystemExit("Different host and guest routers. Check UTM Bridged mode before measuring.")
    print("Host and guest use the same DHCP router.", flush=True)


def collect(sync, dest):
    inbox = ROOT / "data" / "inbox"
    inbox.mkdir(mode=0o700, parents=True, exist_ok=True)
    subprocess.run(sync + ["--include=*.json", "--exclude=*", dest + "/data/outbox/", str(inbox) + "/"],
                   check=True)
    report.build()


def run(action):
    alias = os.environ.get("BENCH_VM", "awg-lab")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", alias):
        raise SystemExit("BENCH_VM must be a single SSH host alias.")
    ssh = SSH + [alias]
    sync = ["rsync", "-rt", "-e", shlex.join(SSH)]
    dest = f"{alias}:{REMOTE}"
    if action == "benchmark":
        args = guest.arguments()
    elif sys.argv[1:]:
        raise SystemExit(f"{action} accepts no arguments.")

    # Refuse to write to the host or an unrelated non-virtual Mac.
    check = 'case "$(/usr/sbin/sysctl -n hw.model)" in VirtualMac*) ;; *) exit 42 ;; esac'
    subprocess.run(ssh + [check], check=True)
    if action in ("status", "benchmark"):
        check_bridge(ssh)
    if action in ("setup", "deploy"):
        subprocess.run(ssh + [f"umask 077; mkdir -p {REMOTE}/bench {REMOTE}/data/outbox"], check=True)
    if action == "setup" and os.environ.get("BENCH_PYTHON_DIR"):
        runtime = Path(os.environ["BENCH_PYTHON_DIR"]).resolve()
        if not (runtime / "bin/python3").is_file() or not (runtime / "lib").is_dir():
            raise SystemExit("BENCH_PYTHON_DIR must contain a standalone Python distribution.")
        subprocess.run(sync + ["-lp", str(runtime) + "/", dest + "/.runtime/"], check=True)
    if action in ("status", "setup"):
        subprocess.run(ssh + [GUEST_PATH + "sw_vers -productVersion && command -v rsync && "
                              "command -v python3 && "
                              """python3 -c 'import sys; print(sys.version); sys.exit(sys.version_info < (3, 9))'"""],
                       check=True)
    elif action == "deploy":
        subprocess.run(sync + RUNNER + [dest + "/bench/"], cwd=ROOT, check=True)
        subprocess.run(ssh + [GUEST_PATH + f"cd {REMOTE} && python3 -m bench.guest --help"], check=True)
    elif action == "benchmark":
        cmd = ["python3", "-m", "bench.guest", args.location, "--rounds", str(args.rounds)]
        if args.trace:
            cmd.append("--trace")
        result = subprocess.run(ssh + [GUEST_PATH + f"cd {REMOTE} && {shlex.join(cmd)}"])
        if result.returncode != 255:
            collect(sync, dest)
        result.check_returncode()
    elif action == "collect":
        collect(sync, dest)
    else:
        raise SystemExit("Unknown guest action")


if __name__ == "__main__":
    try:
        run(sys.argv.pop(1))
    except subprocess.CalledProcessError as exc:
        if exc.returncode == 42:
            raise SystemExit("SSH destination is not a VirtualMac guest.")
        raise SystemExit(f"Guest action failed ({exc.returncode}). Check SSH and guest prerequisites.")
