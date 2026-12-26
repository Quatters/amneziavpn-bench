"""One manual location at a time. No credentials or VPN control."""

import argparse
import json
import os
import re
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from ipaddress import IPv4Address
from uuid import uuid4

from .plan import locations
from .records import ROOT, publish


# (label, hostname, path, accepted HTTP statuses)
TARGETS = (
    ("Cloudflare", "cp.cloudflare.com", "/generate_204", (204,)),
    ("OpenAI API", "api.openai.com", "/v1/models", (401,)),
    ("ChatGPT", "chatgpt.com", "/", (200,)),
    ("Gemini API", "generativelanguage.googleapis.com", "/$discovery/rest?version=v1beta", (200,)),
    ("GitHub", "github.com", "/robots.txt", (200,)),
    ("npm", "registry.npmjs.org", "/-/ping", (200,)),
    ("PyPI", "pypi.org", "/simple/", (200,)),
    ("Docker Registry", "registry-1.docker.io", "/v2/", (401,)),
    ("GHCR", "ghcr.io", "/v2/", (401,)),
    ("YouTube", "www.youtube.com", "/robots.txt", (200,)),
)
STATE = ROOT / "data" / "direct.json"
OUT = ROOT / "data" / "outbox"
# These endpoints return 404 and 405 respectively for HEAD on a working route.
GET_HOSTS = {"generativelanguage.googleapis.com", "ghcr.io"}
CURL = ["/usr/bin/curl", "-q", "-4", "--noproxy", "*", "--silent",
        "--connect-timeout", "5", "--max-time", "10"]


class GuardError(RuntimeError):
    """The guest or network path could not be verified."""


def require_guest():
    model = subprocess.check_output(["/usr/sbin/sysctl", "-n", "hw.model"], text=True).strip()
    if not os.environ.get("SSH_CONNECTION") or not model.startswith("VirtualMac"):
        raise GuardError("Expected an SSH session on a VirtualMac guest.")


def resolve(host, direct):
    started = time.monotonic()
    ip = socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
    dns = round((time.monotonic() - started) * 1000, 2)
    if not IPv4Address(ip).is_global or IPv4Address(ip).is_multicast:
        raise GuardError(f"{host} resolved to a non-public IPv4 address.")
    route = subprocess.check_output(["/sbin/route", "-n", "get", ip], text=True, timeout=5)
    match = re.search(r"interface:\s+(\S+)", route)
    if not match or not re.fullmatch(r"en\d+" if direct else r"utun\d+", match[1]):
        raise GuardError(f"Unexpected route for {host}. Check VPN state and split tunneling.")
    return ip, dns, match[1]


def curl_to(host, path, ip):
    # Reuse exactly the address whose route was checked.
    return CURL + ["--resolve", f"{host}:443:{ip}", f"https://{host}{path}"]


def exit_info(direct):
    host = "www.cloudflare.com"
    ip, _, interface = resolve(host, direct)
    result = subprocess.check_output(
        curl_to(host, "/cdn-cgi/trace", ip) + ["--fail", "--max-filesize", "4096"],
        text=True, timeout=12,
    )
    fields = dict(line.split("=", 1) for line in result.splitlines() if "=" in line)
    country = fields.get("loc", "")
    address = fields.get("ip", "")
    if not re.fullmatch("[A-Z]{2}", country) or not IPv4Address(address).is_global:
        raise GuardError("Cannot confirm the guest exit.")
    return {"ip": address, "country": country, "interface": interface}


def probe(target, direct):
    name, host, path, accepted = target
    method = "GET" if host in GET_HOSTS else "HEAD"
    sample = {"target": name, "method": method, "ok": False, "ttfb_ms": None}
    try:
        ip, dns, interface = resolve(host, direct)
    except socket.gaierror:
        return dict(sample, outcome="dns")
    sample.update(ip=ip, dns_ms=dns, interface=interface)
    fmt = "%{http_code} %{time_namelookup} %{time_connect} %{time_appconnect} %{time_starttransfer}"
    request = ["--max-filesize", "1048576"] if method == "GET" else ["--head"]
    cmd = curl_to(host, path, ip) + request + ["--output", "/dev/null", "--write-out", fmt]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=12)
    except subprocess.TimeoutExpired:
        return dict(sample, outcome="timeout")
    if result.returncode:
        return dict(sample, outcome="timeout" if result.returncode == 28 else f"curl:{result.returncode}")
    code, lookup, tcp, tls, first = result.stdout.split()
    sample.update(outcome=code, ok=int(code) in accepted,
                  tcp_ms=round((float(tcp) - float(lookup)) * 1000, 2),
                  tls_ms=round((float(tls) - float(tcp)) * 1000, 2),
                  ttfb_ms=round(float(first) * 1000 + dns, 2))
    return sample


def route_exception(table):
    rows = [line.split() for line in table.splitlines() if len(line.split()) >= 4]
    gateways = {(r[1], r[3]) for r in rows if r[0] == "default" and r[3].startswith("en")}
    ips = set()
    for dest, gateway, flags, interface, *_ in rows:
        if (gateway, interface) not in gateways or "G" not in flags or not dest.endswith("/32"):
            continue
        ip = IPv4Address(dest[:-3])
        if ip.is_global and not ip.is_multicast:
            ips.add(str(ip))
    return ips.pop() if len(ips) == 1 else None


def trace_to(host, ip, interface):
    args = ["/usr/sbin/traceroute", "-n", "-q", "1", "-m", "24", "-w", "1", ip]
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=30)
        return dict(host=host, ip=ip, interface=interface, status=result.returncode,
                    hops=result.stdout.splitlines())
    except subprocess.TimeoutExpired:
        return dict(host=host, ip=ip, interface=interface, status="timeout", hops=[])


def trace(direct):
    ip, _, interface = resolve("github.com", direct)
    return trace_to("github.com", ip, interface)


def ingress_trace():
    table = subprocess.check_output(["/usr/sbin/netstat", "-nr", "-f", "inet"], text=True, timeout=5)
    candidate = route_exception(table)
    if candidate:
        ip, _, interface = resolve(candidate, True)
        return trace_to("Possible VPN ingress", ip, interface)


def ping(direct):
    ip, _, interface = resolve("1.1.1.1", direct)
    result = subprocess.run(["/sbin/ping", "-n", "-c", "15", "-t", "19", ip],
                            text=True, capture_output=True, timeout=23)
    sent = re.search(r"(\d+) packets transmitted", result.stdout)
    times = [float(ms) for ms in re.findall(r"time=([\d.]+) ms", result.stdout)]
    return dict(ip=ip, interface=interface, sent=int(sent[1]) if sent else 0, rtt_ms=times)


def run_round(item, direct, with_trace):
    with ThreadPoolExecutor(max_workers=3) as pool:
        rtt = pool.submit(ping, direct)
        if with_trace:
            path = pool.submit(trace, direct)
            if not direct:
                ingress = pool.submit(ingress_trace)
        item["samples"] = [probe(t, direct) for t in TARGETS]
        item["ping"] = rtt.result()
        if with_trace:
            item["trace"] = path.result()
            if not direct:
                item["ingress"] = ingress.result()


def measure(location, rounds, with_trace):
    direct = location == "DIRECT"
    if not direct and not STATE.exists():
        raise GuardError("Run a direct baseline with the guest VPN off first.")
    initial = exit_info(direct)
    if not direct and initial["ip"] == json.loads(STATE.read_text())["ip"]:
        raise GuardError("The public IP still matches the direct baseline.")
    print(f"Selected {location} · observed {initial['country']} via {initial['interface']}", flush=True)
    session = uuid4().hex
    for index in range(rounds):
        if index:
            time.sleep(30)
            if exit_info(direct) != initial:
                raise GuardError("Exit changed between rounds.")
        item = dict(version=1, session=session, location=location, country=initial["country"],
                    exit_ip=initial["ip"], started=datetime.now(timezone.utc).isoformat())
        run_round(item, direct, with_trace and index == 0)
        samples = item["samples"]
        paths = samples + [item["ping"], item.get("trace", {})]
        if any(s.get("interface", initial["interface"]) != initial["interface"] for s in paths):
            raise GuardError("Targets used different interfaces. Discarding this round.")
        if exit_info(direct) != initial:
            raise GuardError("Exit changed during measurement. Discarding this round.")
        publish(OUT, item)
        if direct:
            STATE.write_text(json.dumps(initial))
        print(f"Round {index + 1}/{rounds}: {sum(s['ok'] for s in samples)}/{len(samples)} passed", flush=True)


def arguments():
    parser = argparse.ArgumentParser(description="Measure the manually selected location in the guest.")
    parser.add_argument("location", choices=["DIRECT"] + [row["id"] for row in locations()])
    parser.add_argument("--rounds", type=int, default=1, metavar="1..60")
    parser.add_argument("--trace", action="store_true", help="Trace GitHub and a unique VPN ingress candidate once")
    args = parser.parse_args()
    if not 1 <= args.rounds <= 60:
        parser.error("--rounds must be between 1 and 60")
    return args


if __name__ == "__main__":
    options = arguments()
    os.umask(0o077)
    try:
        require_guest()
        measure(options.location, options.rounds, options.trace)
    except (OSError, ValueError, GuardError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Stopped: {error}")
