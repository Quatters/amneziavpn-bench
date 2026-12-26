import json
import sqlite3
import subprocess
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bench import guest, remote, report


class GuardTests(unittest.TestCase):
    @patch("bench.remote.subprocess.run")
    def test_shared_or_missing_guest_router_blocks_measurements(self, run):
        home = subprocess.CompletedProcess([], 0, "192.168.0.1\n")
        for other in (subprocess.CompletedProcess([], 0, "192.168.64.1\n"),
                      subprocess.CompletedProcess([], 1, "")):
            run.side_effect = [home, other]
            with self.assertRaises(SystemExit):
                remote.check_bridge(["ssh", "test-vm"])
        run.side_effect = [home, home]
        remote.check_bridge(["ssh", "test-vm"])

    def test_only_unique_public_gateway_exception_is_traced(self):
        rows = """default 192.168.0.1 UGScg en0
        192.168.0.1/32 link#5 UCS en0
        10.0.0.5/32 192.168.0.1 UGSc en0
        1.1.1.1/32 192.168.0.1 UGSc en0
        """
        self.assertEqual(guest.route_exception(rows), "1.1.1.1")
        self.assertIsNone(guest.route_exception(rows + "8.8.8.8/32 192.168.0.1 UGSc en0"))
        self.assertIsNone(guest.route_exception(""))

    @patch("bench.guest.resolve", return_value=("1.1.1.1", 0, "utun4"))
    @patch("bench.guest.subprocess.run")
    def test_missing_ping_replies(self, run, _):
        run.return_value = subprocess.CompletedProcess([], 0, "time=25.7 ms\n3 packets transmitted")
        result = guest.ping(False)
        self.assertEqual(result["sent"], 3)
        self.assertEqual(result["rtt_ms"], [25.7])

    @patch.dict("os.environ", {"SSH_CONNECTION": "test"})
    @patch("bench.guest.subprocess.check_output", return_value="Mac17,1\n")
    def test_physical_mac_rejected_even_over_ssh(self, _):
        with self.assertRaises(guest.GuardError):
            guest.require_guest()

    @patch("bench.guest.socket.getaddrinfo", return_value=[(None,) * 4 + (("1.1.1.1", 443),)])
    @patch("bench.guest.subprocess.check_output")
    def test_wrong_route(self, command, _):
        command.return_value = "interface: en0\n"
        self.assertEqual(guest.resolve("test", True)[2], "en0")
        with self.assertRaises(guest.GuardError):
            guest.resolve("test", False)
        command.return_value = "interface: utun4\n"
        with self.assertRaises(guest.GuardError):
            guest.resolve("test", True)

    @patch("bench.guest.resolve", return_value=("1.1.1.1", 8, "utun3"))
    @patch("bench.guest.subprocess.run")
    def test_expected_auth_and_failures(self, run, _):
        target = next(t for t in guest.TARGETS if t[0] == "Docker Registry")
        run.return_value = subprocess.CompletedProcess([], 0, "401 0.001 0.031 0.092 0.130")
        s = guest.probe(target, False)
        self.assertTrue(s["ok"])
        self.assertEqual((s["dns_ms"], s["tcp_ms"], s["tls_ms"], s["ttfb_ms"]), (8, 30, 61, 138))
        self.assertIn("registry-1.docker.io:443:1.1.1.1", run.call_args.args[0])
        run.return_value = subprocess.CompletedProcess([], 0, "403 0.001 0.031 0.092 0.130")
        self.assertFalse(guest.probe(target, False)["ok"])
        run.return_value = subprocess.CompletedProcess([], 28)
        self.assertEqual(guest.probe(target, False)["outcome"], "timeout")

    @patch("bench.guest.resolve", return_value=("1.1.1.1", 8, "en0"))
    @patch("bench.guest.subprocess.run")
    def test_get_only_for_endpoints_that_reject_head(self, run, _):
        for target in guest.TARGETS:
            code = target[3][0]
            run.return_value = subprocess.CompletedProcess([], 0, f"{code} 0 0.1 0.2 0.3")
            sample = guest.probe(target, True)
            get = target[0] in {"GHCR", "Gemini API"}
            self.assertEqual(sample["method"], "GET" if get else "HEAD")
            self.assertEqual("--head" in run.call_args.args[0], not get)
            self.assertEqual("--max-filesize" in run.call_args.args[0], get)
            if get:
                legacy = dict(sample, ok=False, outcome="405")
                del legacy["method"]
                groups = list(report.summary([dict(location="DIRECT", country="RU", samples=[legacy, sample])]))
                self.assertEqual([g["passed"] for g in groups], [1, 0])


class PipelineTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        for name, result in (("ping", dict(sent=1, rtt_ms=[35])), ("ingress_trace", None)):
            p = patch.object(guest, name, return_value=result)
            p.start()
            self.addCleanup(p.stop)
        for name in ("OUT", "STATE"):
            p = patch.object(guest, name, folder / name)
            p.start()
            self.addCleanup(p.stop)
        self.direct = dict(ip="192.0.2.1", country="RU", interface="en0")
        self.vpn = dict(ip="192.0.2.2", country="KR", interface="utun4")

    @patch("bench.guest.exit_info")
    @patch("bench.guest.probe")
    def test_guard_discards_invalid_rounds(self, probe, info):
        with self.assertRaises(guest.GuardError):
            guest.measure("JP", 1, False)
        info.assert_not_called()
        guest.STATE.write_text(json.dumps(self.direct))
        info.return_value = self.direct
        with self.assertRaises(guest.GuardError):
            guest.measure("JP", 1, False)
        probe.assert_not_called()
        info.side_effect = [self.vpn, self.direct]
        probe.return_value = dict(ok=True)
        with self.assertRaises(guest.GuardError):
            guest.measure("JP", 1, False)
        self.assertFalse(guest.OUT.exists())

    @patch("bench.guest.trace")
    @patch("bench.guest.probe")
    @patch("bench.guest.exit_info")
    def test_direct_then_vpn_through_sqlite_and_html(self, info, probe, trace):
        info.side_effect = [self.direct, self.direct, self.vpn, self.vpn]
        trace.return_value = dict(host="github.com", ip="192.0.2.3", status=0, hops=["1 <hop>"])
        probe.side_effect = lambda t, direct: dict(target=t[0], ok=True, outcome="200", ttfb_ms=35)
        guest.measure("DIRECT", 1, False)
        guest.measure("JP", 1, True)
        with closing(sqlite3.connect(":memory:")) as db:
            records = report.load(db, guest.OUT)
        self.assertEqual(len(records), 2)
        html = report.render(records)
        self.assertIn("1 &lt;hop&gt;", html)
        self.assertIn("<td>JP · Japan</td><td>KR · South Korea</td>", html)
        self.assertIn("YouTube", html)

    @patch.dict("os.environ", {"BENCH_VM": "test-vm"})
    @patch("bench.remote.subprocess.run")
    @patch("sys.argv", ["remote"])
    def test_only_runner_is_deployed(self, run):
        remote.run("deploy")
        sync = next(c.args[0] for c in run.call_args_list if c.args[0][0] == "rsync")
        self.assertEqual(sync[-1], "test-vm:amneziavpn-bench/bench/")
        self.assertEqual(sync[4:-1], remote.RUNNER)
        self.assertTrue(all((guest.ROOT / f).is_file() for f in remote.RUNNER))
        self.assertFalse(any("report" in f or "data/" in f for f in sync))
        self.assertIn(".runtime/bin", run.call_args.args[0][-1])

    @patch("bench.remote.subprocess.run")
    @patch("sys.argv", ["remote"])
    def test_setup_can_copy_a_separate_runtime(self, run):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {"BENCH_PYTHON_DIR": tmp,
                                                                    "BENCH_VM": "test-vm"}):
            root = Path(tmp).resolve()
            with self.assertRaises(SystemExit):
                remote.run("setup")
            (root / "bin").mkdir()
            (root / "lib").mkdir()
            (root / "bin/python3").touch()
            remote.run("setup")
            copies = [c.args[0] for c in run.call_args_list if c.args[0][0] == "rsync"]
            self.assertEqual(len(copies), 1)
            self.assertEqual(copies[0][-2:], [str(root) + "/", "test-vm:amneziavpn-bench/.runtime/"])

    @patch.dict("os.environ", {"BENCH_VM": "-oProxyCommand=test"})
    @patch("bench.remote.subprocess.run")
    def test_reject_ssh_options_in_alias(self, run):
        with self.assertRaises(SystemExit):
            remote.run("deploy")
        run.assert_not_called()
