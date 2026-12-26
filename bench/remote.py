"""Host commands use a dedicated SSH alias and a fixed directory in the VM."""

import os
import re
import shlex
import subprocess
import sys

from . import guest, report
from .records import ROOT

SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "StrictHostKeyChecking=yes"]
REMOTE = "amneziavpn-bench"
RUNNER = ["bench/" + name for name in ("__init__.py", "guest.py", "plan.py", "records.py", "locations.csv")]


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
    if action in ("status", "setup"):
        subprocess.run(ssh + ["sw_vers -productVersion && command -v rsync && "
                              """python3 -c 'import sys; print(sys.version); sys.exit(sys.version_info < (3, 9))'"""],
                       check=True)
        if action == "setup":
            subprocess.run(ssh + [f"umask 077; mkdir -p {REMOTE}/bench {REMOTE}/data/outbox"], check=True)
    elif action == "deploy":
        subprocess.run(ssh + [f"umask 077; mkdir -p {REMOTE}/bench {REMOTE}/data/outbox"], check=True)
        subprocess.run(sync + RUNNER + [dest + "/bench/"], cwd=ROOT, check=True)
        subprocess.run(ssh + [f"cd {REMOTE} && python3 -m bench.guest --help"], check=True)
    elif action == "benchmark":
        cmd = ["python3", "-m", "bench.guest", args.location, "--rounds", str(args.rounds)]
        if args.trace:
            cmd.append("--trace")
        result = subprocess.run(ssh + [f"cd {REMOTE} && {shlex.join(cmd)}"])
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
