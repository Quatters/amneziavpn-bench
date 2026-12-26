import unittest
from unittest.mock import Mock, patch

from bench.window import Window, WindowError, connect, home, result


def page(state, country):
    return [dict(x=195, y=y, text=text) for y, text in (
        (191, state), (410, "Split tunneling disabled"), (501, "Amnezia Premium"),
        (549, country), (596, "AmneziaWG"))]


LIST = [dict(x=156, y=150, text="Allowlists • 1")]
ROW = dict(x=105, y=294, text="Japan")


class WindowTests(unittest.TestCase):
    def test_requires_explicit_vm_and_matching_mac(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(WindowError):
                Window()
        with patch.dict("os.environ", BENCH_UTM_ID="00000000-0000-0000-0000-000000000000"):
            w = Window()
        with patch.object(w, "script", return_value="02:00:00:00:00:01"), \
                patch("bench.window.check_bridge"), \
                patch("bench.window.run", side_effect=["VirtualMac1,1", "ether 02:00:00:00:00:02"]):
            with self.assertRaises(WindowError):
                w.verify_guest()

    def test_do_not_select_duplicates_or_search_box(self):
        for labels in (LIST + [ROW, ROW], LIST + [dict(ROW, y=98)],
                       LIST + [ROW, dict(ROW, text="Error")], [ROW]):
            with self.assertRaises(WindowError):
                result(labels, "Japan")
        w = Mock()
        with self.assertRaises(WindowError):
            connect(w, "USA")
        w.click.assert_not_called()

    def test_unexpected_dialog_or_protocol_stops_before_input(self):
        for screen in (page("Connected", "Turkey") + [dict(ROW, text="Warning")],
                       page("Connecting", "Japan"), page("Connect", "Japan")[:-1] + [dict(ROW, text="VLESS")]):
            with self.assertRaises(WindowError):
                home(screen)

    def test_known_flag_artifacts_do_not_confuse_regions(self):
        self.assertEqual(home(page("Connect", "EE Georgia >")), ("Connect", "Georgia"))
        self.assertEqual(home(page("Connect", "= Estonia >")), ("Connect", "Estonia"))
        self.assertEqual(home(page("Connect", "Мехісo >")), ("Connect", "Mexico"))
        self.assertEqual(result(LIST + [dict(ROW, text="* Vietnam")], "Vietnam"), (105, 294))
        with self.assertRaises(WindowError):
            result(LIST + [dict(ROW, text="USA West")], "USA")

    @patch("bench.window.time.sleep")
    def test_confirm_selection_and_connection(self, sleep):
        w = Mock()
        w.screen.side_effect = [page("Connected", "Turkey"), page("Connect", "Turkey"),
                                LIST, LIST + [ROW], page("Connect", "Japan >"),
                                page("Connected", "Japan") + [dict(ROW, text=">"), dict(ROW, text="+")]]
        connect(w, "Japan")
        w.search.assert_called_once_with("Japan")
        self.assertEqual(w.click.call_count, 4)

    @patch("bench.window.time.sleep")
    def test_selection_mismatch_never_connects(self, sleep):
        w = Mock()
        w.screen.side_effect = [page("Connect", "Turkey"), LIST, LIST + [ROW], page("Connect", "Turkey")]
        with self.assertRaises(WindowError):
            connect(w, "Japan")
        self.assertEqual(w.click.call_count, 2)
