"""The live suite's own logic, without the app: known answers, number reading, safety guards.

tests/live drives a running Earendel.app and is not part of check.sh; what it decides by itself
(the totals it expects, how it reads «2.064,54», which session it may delete) is tested here.
"""

import contextlib
import csv
import io
import random
import re
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent / "live"))

import known_answers as fixtures  # noqa: E402
import livekit  # noqa: E402
import settings_pages  # noqa: E402
import scenarios  # noqa: E402
import suite  # noqa: E402


class KnownAnswers(unittest.TestCase):
    def test_csv_totals_match_the_file(self):
        text, totals = fixtures.utility_csv(random.Random(7))
        again: dict[int, Decimal] = {}
        for row in csv.DictReader(io.StringIO(text), delimiter=";"):
            year = int(row["data"][:4])
            again[year] = again.get(year, Decimal(0)) + Decimal(row["importo"].replace(",", "."))
        self.assertEqual(totals, again)
        self.assertEqual(sorted(totals), [2023, 2024, 2025])
        self.assertEqual(len(text.splitlines()), 1 + 3 * 10 * 4)

    def test_every_run_has_new_numbers(self):
        self.assertNotEqual(fixtures.utility_csv(random.Random(1))[1], fixtures.utility_csv(random.Random(2))[1])

    def test_long_document_plants_each_fact_once_away_from_the_ends(self):
        text, facts = fixtures.long_document(random.Random(3), kilobytes=60)
        self.assertGreater(len(text.encode()), 60 * 1024)
        tenth = len(text) // 10
        for _, answer in facts:
            at = text.find(answer)
            self.assertGreater(at, tenth, answer)
            self.assertLess(at, len(text) - tenth, answer)

    def test_arithmetic(self):
        question, product = fixtures.arithmetic(random.Random(5))
        a, b = [int(n) for n in re.findall(r"\d+", question)]
        self.assertEqual(a * b, product)


class ReadingNumbers(unittest.TestCase):
    def test_italian_and_english_forms(self):
        for text in ("Nel 2023 hai speso 2.064,54 €.", "2064,54 euro", "total 2,064.54", "2064.54", "2 064,54"):
            self.assertTrue(fixtures.has_number(text, Decimal("2064.54")), text)

    def test_other_numbers_do_not_match(self):
        self.assertFalse(fixtures.has_number("2.064,45 e 1.946,69", Decimal("2064.54")))
        self.assertFalse(fixtures.has_number("circa 2.064 euro", Decimal("2064.54")))

    def test_integers(self):
        self.assertTrue(fixtures.has_number("Fa 2.162.", 2162))
        self.assertTrue(fixtures.has_number("10080", 10080))

    def test_format_it(self):
        self.assertEqual(fixtures.format_it(Decimal("2064.5")), "2.064,50")
        self.assertEqual(fixtures.format_it(Decimal("12.3"), thousands=False), "12,30")

    def test_names(self):
        self.assertTrue(fixtures.has_text("Il guardiano era OTTAVIA MERLINI.", "Ottavia Merlini"))


class FakeDriver(livekit.Driver):
    """Answers find/texts from a script; records every action."""

    def __init__(self, sheet_text: str, page: list[str]):
        super().__init__(dry=False)
        self.sheet_text, self.page, self.actions = sheet_text, page, []

    def run(self, *args, pid=True, quiet=False):
        self.actions.append(args)
        return 0, ""

    def menu(self, item, bar=None):
        self.actions.append(("menu", item))

    def texts(self, window=None, web=False, sheet=False, within=None):
        return [self.sheet_text] if sheet else self.page

    def find(self, *a, **kw):
        return []

    def wait(self, check, timeout, every=0.5):
        return check()


def ctx_with(driver) -> scenarios.Ctx:
    ctx = scenarios.Ctx(d=driver, opts=scenarios.Options(), run_dir=Path(tempfile.mkdtemp()), run_id="r0", rng=random.Random(0))
    ctx.result = livekit.Result("t", "t")
    return ctx


class OnlyTestSessions(unittest.TestCase):
    def pressed(self, driver):
        return [a[2] for a in driver.actions if a[0] == "press"]

    def test_delete_refused_when_the_sheet_names_another_session(self):
        d = FakeDriver("Eliminare «Lista della spesa»? La sessione e i suoi messaggi vengono cancellati.", [])
        ok, detail = ctx_with(d).delete_shown()
        self.assertFalse(ok)
        self.assertIn("refused", detail)
        self.assertEqual(self.pressed(d), ["=Annulla"])

    def test_delete_goes_ahead_for_a_test_session(self):
        d = FakeDriver("Eliminare «[prova] chat r0»?", [])
        ok, _ = ctx_with(d).delete_shown()
        self.assertTrue(ok)
        self.assertEqual(self.pressed(d), ["=Elimina"])

    def test_cleanup_leaves_a_chat_that_is_not_this_runs(self):
        d = FakeDriver("Eliminare «[prova] x»?", ["Ciao, come stai?", "Bene."])
        ctx = ctx_with(d)
        ctx.finish_session("[prova] Quanto fa 12 per 13?", "chat")
        self.assertFalse(any(a[0] == "menu" for a in d.actions), d.actions)
        self.assertEqual(ctx.result.checks[-1].status, "NOTE")

    def test_messages_carry_the_test_prefix(self):
        self.assertEqual(livekit.TEST_PREFIX, "[prova]")


class SettingsFromTheSource(unittest.TestCase):
    def test_pages_follow_the_app(self):
        pages = dict(settings_pages.pages())
        self.assertEqual(list(pages)[0], "Generale")
        self.assertIn("Sotto-agenti", pages["Modelli"])
        self.assertNotIn("Aiutanti", [s for subs in pages.values() for s in subs])
        self.assertEqual(pages["Scorciatoie"], ["Scorciatoie"])
        self.assertNotIn("Fornitori", pages)
        self.assertEqual(pages["Modelli"], ["Sul Mac", "Fornitori cloud", "Sotto-agenti", "Riserva"])

    def test_menu_entries_land_on_their_page(self):
        menu = dict(settings_pages.menu_pages())
        self.assertEqual(menu["Modelli cloud…"], ["Modelli", "Fornitori cloud"])
        self.assertEqual(menu["Modelli di Arc…"], ["Modelli", "Sul Mac"])
        self.assertEqual(menu["Progetti locali…"], ["Progetti"])
        self.assertFalse(any(k.startswith(("Esporta", "Verifica")) for k in menu))

    def test_a_renamed_page_is_expected_at_once(self):
        source = settings_pages.SOURCE.read_text().replace('L("Sotto-agenti")', 'L("Agenti di supporto")')
        self.assertIn("Agenti di supporto", dict(settings_pages.pages(source))["Modelli"])


class InventoryPartD(unittest.TestCase):
    """Part D of output/final26-inventario.md: one check per row, in order, none left out."""

    INVENTORY = Path(__file__).resolve().parents[1] / "output" / "final26-inventario.md"

    def test_part_d_has_exactly_the_inventory_ids(self):
        from inventory_parts import part_d
        ids = [row.id for row in part_d.CHECKS]
        self.assertEqual(ids, [f"D-{n:03d}" for n in range(1, 131)])
        self.assertTrue(all(row.title and callable(row.run) for row in part_d.CHECKS))

    def test_an_alert_button_is_never_a_pages_own(self):
        from inventory_parts import common_d

        class Fake:
            dry = False
            def find(self, role, match, **kw):
                return [{"window": "Impostazioni", "sheet": "0", "title": "Elimina"},  # a memory row's
                        {"window": "", "sheet": "0", "title": "Elimina"}]  # the alert's
            def wait(self, check, timeout):
                return check()
        ctx = mock.Mock(d=Fake(), L=lambda x: x)
        self.assertEqual(common_d._alert_button(ctx, "Elimina", None), 2)

    def test_every_row_closes_what_it_left_open_even_when_it_fails(self):
        from inventory_parts import part_d
        self.assertTrue(all(row.run.__name__ == "checked" for row in part_d.CHECKS))

        def broken(ctx):
            raise livekit.Blocked("press failed (-25204)")
        with mock.patch.object(part_d, "d_dismiss", return_value=["alert in «»"]) as dismiss:
            with self.assertRaises(livekit.Blocked):
                part_d.guarded(broken)(mock.Mock())
            self.assertEqual(dismiss.call_count, 1)
            self.assertIn("closed after the row: alert", part_d.guarded(lambda ctx: ("PASS", "ok"))(mock.Mock())[1])

    def test_every_changed_reason_cites_a_line_still_in_the_source(self):
        from inventory_parts import part_d
        from inventory_parts.common_d import d_source_line
        text = Path(part_d.__file__).read_text()
        cites = re.findall(r'"(\w+\.swift)", "((?:[^"\\]|\\.)*)"', text)
        self.assertGreaterEqual(len(cites), 25)
        missing = [(f, n) for f, n in cites if not d_source_line(f, n.replace('\\"', '"').replace("\\\\", "\\"))]
        self.assertEqual(missing, [])

    def test_quick_entry_keys_follow_the_documented_combination(self):
        from inventory_parts import part_d
        with mock.patch.object(part_d, "d_default", return_value="control+option+40"):
            self.assertEqual(part_d._quick_entry_keys(), (40, "ctrl,opt"))
        with mock.patch.object(part_d, "d_default", return_value=None):
            self.assertEqual(part_d._quick_entry_keys(), (49, "ctrl,opt"))

    def test_part_d_follows_the_inventory_file_when_present(self):
        # The inventory lives in output/ of the main checkout (not tracked); a worktree has none.
        if not self.INVENTORY.exists():
            self.skipTest("output/final26-inventario.md is not in this checkout")
        from inventory_parts import part_d
        text = self.INVENTORY.read_text()
        section = text[text.index("## D. "):text.index("## E. ")]
        rows = re.findall(r"^\| (D-\d{3}) \| [^|]*\| ([^|]*)\|", section, re.M)
        self.assertEqual([(row.id, row.title) for row in part_d.CHECKS], [(i, t.strip()) for i, t in rows])


class TextEntry(unittest.TestCase):
    """Unicode keys first; when they do not land, ⌘V of the text, the pasteboard put back."""

    class Field(FakeDriver):
        def __init__(self, typing_lands: bool):
            super().__init__("", [])
            self.field, self.typing_lands = "", typing_lands

        def type(self, text):
            self.actions.append(("type", text))
            if self.typing_lands:
                self.field += text

        def paste(self, text=None, file=None, scratch=None):
            self.actions.append(("paste", text))
            self.field += text or ""

    def entered(self, typing_lands: bool, no_pasteboard: bool = False):
        d = self.Field(typing_lands)
        ctx = ctx_with(d)
        ctx.opts.no_pasteboard = no_pasteboard
        how = ctx.enter("[prova] ciao", lambda: "[prova] ciao" in d.field, lambda: None)
        return how, d, ctx

    def test_typed_when_the_keys_land(self):
        how, d, ctx = self.entered(True)
        self.assertEqual(how, "typed")
        self.assertFalse(any(a[0] == "paste" for a in d.actions))

    def test_pasted_when_they_do_not_and_from_then_on(self):
        how, d, ctx = self.entered(False)
        self.assertEqual(how, "pasted")
        self.assertFalse(ctx.typing_works)
        d.field = ""
        self.assertEqual(ctx.enter("[prova] due", lambda: "[prova] due" in d.field, lambda: None), "pasted")
        self.assertEqual([a[0] for a in d.actions].count("type"), 1)

    def test_no_pasteboard_means_blocked(self):
        with self.assertRaises(livekit.Blocked):
            self.entered(False, no_pasteboard=True)


class PasteboardCopy(unittest.TestCase):
    """Security review 2026-11-02 (S3): the person's saved pasteboard (a password, perhaps) was
    written to the report folder or /tmp/pasteboard-<pid>.plist with the default mode, and stayed
    there when the run was killed. Now: a folder of this account only, removed after the paste."""

    def test_the_saved_copy_is_private_and_removed(self):
        seen = {}

        def run(*args, pid=True, quiet=False):
            if args[0] == "pasteboard-save":
                path = Path(args[1])
                seen["dir_mode"] = path.parent.stat().st_mode & 0o777
                seen["path"] = path
                path.write_bytes(b"copia della persona")
            if args[0] == "pasteboard-text":
                return 0, "7"
            if args[0] == "pasteboard-restore":
                seen["restored"] = args[1:]
            return 0, ""

        d = livekit.Driver(_pid=123)
        report = Path(tempfile.mkdtemp())
        with mock.patch.object(d, "run", side_effect=run), mock.patch("time.sleep"):
            d.paste(text="[prova] ciao", scratch=report)
        self.assertEqual(seen["dir_mode"], 0o700)
        self.assertFalse(str(seen["path"]).startswith(str(report)), "never in the report folder")
        self.assertNotEqual(seen["path"].parent, Path("/tmp"))
        self.assertEqual(seen["restored"], (str(seen["path"]), "7"))
        self.assertFalse(seen["path"].parent.exists(), "the copy goes with its folder")
        self.assertEqual(list(report.iterdir()), [])


class MenusAsTheyAreNow(unittest.TestCase):
    class Menus(FakeDriver):
        def __init__(self, items):
            super().__init__("", [])
            self.items = items

        menu = livekit.Driver.menu

        def menu_bars(self):
            return list(self.items)

        def menu_items(self, bar):
            return self.items[bar]

    def test_the_title_with_or_without_ellipsis(self):
        d = self.Menus({"Earendel": {"Impostazioni…": True, "Lingua…": True}, "Vista": {}})
        with mock.patch("time.sleep"):
            d.menu("Lingua", bar="Earendel")
        self.assertIn(("menu", "Earendel", "Lingua…"), d.actions)

    def test_an_unreadable_menu_bar_says_so(self):
        with self.assertRaisesRegex(livekit.Blocked, "not answering accessibility"):
            self.Menus({}).menu("Lingua")


class SendingIsProvedByTheHost(unittest.TestCase):
    def test_falls_back_to_the_send_button_when_return_sends_nothing(self):
        events = Path(tempfile.mkdtemp()) / "events.jsonl"
        events.write_text("")

        class Page(FakeDriver):
            def press(self, role, match, **kw):
                self.actions.append(("press", role, match))
                if match == "#send-message-button":
                    events.write_text('{"event":"request","request_id":"x"}\n')
                return True

        d = Page("", [])
        ctx = ctx_with(d)
        ctx.events = livekit.Tail(events)
        ctx.composer_text = lambda: "[prova] ciao"
        with mock.patch("time.sleep"):
            ctx.submit("[prova] ciao", ctx.events.mark(), "pasted")
        self.assertEqual([a[0] for a in d.actions if a[0] in ("key", "press")][-1], "press")
        self.assertIn("send button", ctx.result.checks[-1].detail)


class ForegroundInput(unittest.TestCase):
    """In --foreground keys are HID events and text a HID ⌘V; in background both go to the pid."""

    def driver(self, foreground):
        d = FakeDriver("", [])
        d.foreground = foreground
        d.frontmost = lambda: True
        return d

    def test_foreground_keys_are_hid_events(self):
        d = self.driver(True)
        with mock.patch("time.sleep"):
            d.key(36)
            d.type("[prova] ciao")
        self.assertEqual(d.actions[0][:2], ("hidkey", "36"))
        self.assertIn(("pasteboard-text", "[prova] ciao"), d.actions)
        self.assertIn(("hidkey", "9", "cmd"), d.actions)
        self.assertFalse(any(a[0] in ("key", "type") for a in d.actions))

    def test_background_keys_go_to_the_pid(self):
        d = self.driver(False)
        with mock.patch("time.sleep"):
            d.key(36)
            d.type("ciao")
        self.assertEqual([a[0] for a in d.actions], ["key", "type"])

    def test_no_pointer_click_in_background(self):
        with self.assertRaises(livekit.Blocked):
            self.driver(False).click_element("AXButton", "=Invia")


class AttachMenu(unittest.TestCase):
    """Open WebUI's «+» («Altro») has a 10-pt strip as its frame: its middle is not the button
    (run of 2026-11-03), so the menu is opened through accessibility before any pointer click."""

    def test_the_plus_menu_is_pressed_before_a_click(self):
        d = FakeDriver("", [])
        d.foreground, d.frontmost = True, lambda: True
        shown = {"menu": False}

        def run(*args, pid=True, quiet=False):
            d.actions.append(args)
            if args[0] == "press" and args[2] == "^Altro":
                shown["menu"] = True
            return 0, ""
        d.run = run
        d.find = lambda role, match, **kw: [{"title": "Allega un file dal Mac"}] if match == "~Allega un file" and shown["menu"] else []
        with mock.patch("time.sleep"):
            self.assertTrue(ctx_with(d)._attach_menu())
        self.assertEqual(d.actions[0][0], "press")
        self.assertFalse(any(a[0] == "click" for a in d.actions))


class NoApp(unittest.TestCase):
    """A failed build leaves no Earendel: the suite refuses with a report, it does not crash."""

    def test_a_missing_launch_path_is_refused_before_anything_is_quit(self):
        import suite
        d = FakeDriver("", [])
        d.app_pids = lambda: []  # whether or not Earendel runs on this Mac now
        opts = scenarios.Options(launch="/nonexistent/Earendel.app", relaunch=True)
        with mock.patch.object(suite, "other_model_jobs", return_value=[]):
            reasons = suite.preflight(d, ctx_with(d), opts)
        self.assertTrue(any("--launch: no app at" in r for r in reasons))
        self.assertTrue(all(a[0] == "trusted" for a in d.actions), d.actions)  # reads only

    def test_capture_without_the_app_does_not_raise(self):
        import suite
        d = FakeDriver("", [])
        d.app_pids = lambda: []
        ctx = ctx_with(d)
        suite._capture(ctx)
        self.assertIn("not running", ctx.result.reason)


class OpenPanel(unittest.TestCase):
    """The open panel is closed whatever happens: left open, its sheet blocks every later step
    (run on final27y, 2026-11-03)."""

    def driver(self, shows_file):
        d = FakeDriver("", [])
        d.foreground, d.frontmost = True, lambda: True
        state = {"panel": True}

        def run(*args, pid=True, quiet=False):
            d.actions.append(args)
            if args[0] == "press" and args[2] in ("=Annulla", "=Apri"):
                state["panel"] = False
            return 0, ""
        d.run = run

        def find(role, match, sheet=False, **kw):
            if sheet and match == "=Apri":
                return [{}] if state["panel"] else []
            if sheet and match == "v~utenze-r0.csv":
                return [{}] if shows_file and state["panel"] else []
            return []
        d.find = find
        return d, state

    def test_a_file_the_panel_does_not_show_closes_it(self):
        d, state = self.driver(shows_file=False)
        with mock.patch("time.sleep"):
            how = ctx_with(d)._open_in_panel(Path("/x/utenze-r0.csv"), lambda: False)
        self.assertEqual(how, "")
        self.assertFalse(state["panel"])
        self.assertIn(("press", "AXButton", "=Annulla"), [a[:3] for a in d.actions])

    def test_a_shown_file_is_opened_with_apri(self):
        d, state = self.driver(shows_file=True)
        with mock.patch("time.sleep"):
            how = ctx_with(d)._open_in_panel(Path("/x/utenze-r0.csv"), lambda: True)
        self.assertEqual(how, "open panel (foreground)")
        self.assertIn(("press", "AXButton", "=Apri"), [a[:3] for a in d.actions])


class PointerMaths(unittest.TestCase):
    """Global points as accessibility and CGEvent share them: the main display at (0, 0), an
    external one above it at negative y (final27y: Earendel's window at {225, -1282})."""
    MAIN = livekit.Rect(0, 0, 2056, 1329)
    ABOVE = livekit.Rect(-232, -1440, 2560, 1440)

    def test_the_middle_of_a_window_on_the_display_above(self):
        w = livekit.Rect(225, -1282, 1645, 1155)
        self.assertEqual(w.center, (1047.5, -704.5))
        self.assertEqual(w.point(0, 0), (225, -1282))
        self.assertEqual(w.point(1, 0.5), (1870, -704.5))

    def test_points_are_matched_to_their_display(self):
        screens = [self.MAIN, self.ABOVE]
        self.assertTrue(livekit.on_displays((1047, -228), screens))
        self.assertTrue(livekit.on_displays((0, -1), screens))  # the last row of the display above
        self.assertTrue(livekit.on_displays((0, 0), screens))   # the first row of the main one
        self.assertFalse(livekit.on_displays((100, -1441), screens))
        self.assertFalse(livekit.on_displays((2400, 100), screens))  # right of the main display

    def test_parse_rect(self):
        self.assertEqual(livekit.parse_rect("225 -1282 1645 1155"), livekit.Rect(225, -1282, 1645, 1155))
        self.assertIsNone(livekit.parse_rect("10 -800"))
        self.assertIsNone(livekit.parse_rect("a b c d"))

    def test_a_drag_moves_in_small_steps_and_ends_exactly(self):
        path = livekit.drag_path(488, -700, 548, -660, step=8)
        self.assertEqual(path[0], (488, -700))
        self.assertEqual(path[-1], (548, -660))
        steps = [((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5 for a, b in zip(path, path[1:])]
        self.assertTrue(all(st <= 8 for st in steps))
        self.assertGreaterEqual(len(livekit.drag_path(5, 5, 5, 5)), 5)  # still some motion events

    def test_modifiers(self):
        self.assertEqual(livekit.mods_arg("shift|cmd|alt"), "shift,cmd,opt")
        self.assertEqual(livekit.mods_arg("Shift"), "shift")
        self.assertEqual(livekit.mods_arg(""), "")
        with self.assertRaises(ValueError):
            livekit.mods_arg("hyper")


class PointerActions(unittest.TestCase):
    def driver(self, foreground=True, frame="484 -1000 8 600", displays="0 0 2056 1329\n-232 -1440 2560 1440"):
        d = FakeDriver("", [])
        d.foreground, d.frontmost = foreground, lambda: True
        d.watched = 0

        def watch():
            d.watched += 1
        d.watch = watch
        replies = {"frame": frame, "displays": displays}
        d.run = lambda *a, **kw: (d.actions.append(a), (0, replies.get(a[0], "")))[1]
        return d

    def sent(self, d, *commands):
        return [a for a in d.actions if a[0] in commands]

    def test_refused_outside_foreground(self):
        d = self.driver(foreground=False)
        for act in (lambda: d.drag(1, 1, 50, 50), lambda: d.double_click(1, 1), lambda: d.right_click(1, 1),
                    lambda: d.middle_click(1, 1), lambda: d.click(1, 1, "shift"),
                    lambda: d.drag_element("AXSplitter", "=Bordo", 60, 0)):
            with self.assertRaises(livekit.Blocked):
                act()
        self.assertEqual(self.sent(d, "drag", "dclick", "rclick", "mclick", "click"), [])

    def test_the_person_is_checked_before_and_after(self):
        d = self.driver()
        with mock.patch("time.sleep"):
            d.double_click(10, 10)
        self.assertEqual(d.watched, 2)

    def test_someone_back_after_the_action_stops_the_run(self):
        d = self.driver()

        def watch():
            d.watched += 1
            if d.watched == 2:
                raise livekit.PersonBack("someone is at the Mac")
        d.watch = watch
        with mock.patch("time.sleep"), self.assertRaises(livekit.PersonBack):
            d.drag(10, 10, 70, 10)
        self.assertEqual(len(self.sent(d, "drag")), 1)

    def test_a_point_off_every_display_moves_nothing(self):
        d = self.driver(displays="0 0 2056 1329")
        with mock.patch("time.sleep"), self.assertRaises(livekit.Blocked):
            d.drag_element("AXSplitter", "=Bordo", 60, 0)  # the edge is on the display above, not connected now
        self.assertEqual(self.sent(d, "drag"), [])

    def test_element_actions_aim_at_the_middle_in_global_points(self):
        d = self.driver()
        with mock.patch("time.sleep"):
            d.right_click_element("AXButton", "^[prova] x", window="Earendel")
            d.middle_click_element("AXRadioButton", "=[prova] x", window="Earendel")
            d.double_click_element("AXSplitter", "=Bordo", window="Earendel")
            d.click_element("AXButton", "^[prova] x", window="Earendel", modifiers="shift")
        self.assertEqual(self.sent(d, "rclick", "mclick", "dclick", "click"),
                         [("rclick", "488", "-700"), ("mclick", "488", "-700"), ("dclick", "488", "-700"),
                          ("click", "488", "-700", "shift")])

    def test_drag_element_sends_the_whole_path(self):
        d = self.driver()
        with mock.patch("time.sleep"):
            d.drag_element("AXSplitter", "=Bordo della barra laterale", 60, 0, window="Earendel")
        (drag,) = self.sent(d, "drag")
        nums = [float(n) for n in drag[1:]]
        self.assertEqual((nums[:2], nums[-2:]), ([488, -700], [548, -700]))
        self.assertGreaterEqual(len(nums) // 2, 8)

    def test_no_frame_no_action(self):
        d = self.driver(frame="")
        with mock.patch("time.sleep"):
            self.assertFalse(d.right_click_element("AXButton", "^[prova] x"))
        self.assertEqual(self.sent(d, "rclick"), [])


class FocusAfterClick(unittest.TestCase):
    def test_a_click_that_does_not_focus_is_reported(self):
        d = FakeDriver("", [])
        d.foreground, d.frontmost = True, lambda: True
        replies = {"focused": "no", "frame": "10 -800 40 20", "displays": "0 0 2056 1329\n-232 -1440 2560 1440", "idle": "1000"}
        d.run = lambda *a, **kw: (d.actions.append(a), (0, replies.get(a[0], "")))[1]
        with mock.patch("time.sleep"):
            self.assertFalse(d.focus("AXTextArea", "#chat-input", window="Earendel", web=True))
        self.assertEqual([a[0] for a in d.actions if a[0] not in ("idle", "displays")], ["frame", "click", "focused", "focus", "focused"])
        self.assertIn(("click", "30", "-790"), d.actions)


class EmptiedComposer(unittest.TestCase):
    def test_an_emptied_composer_waits_for_the_late_request(self):
        events = Path(tempfile.mkdtemp()) / "events.jsonl"
        events.write_text("")
        d = FakeDriver("", [])
        ctx = ctx_with(d)
        ctx.events = livekit.Tail(events)
        box = {"text": "[prova] ciao"}
        ctx.composer_text = lambda: box["text"]

        def key(code, mods=""):
            box["text"] = ""  # the page took the message (it uploads the file first)
        d.key = key
        waits = []

        def wait(check, timeout, every=0.5):
            waits.append(timeout)
            if timeout == 60:
                events.write_text('{"event":"request","request_id":"x"}\n')
            return check()
        d.wait = wait
        with mock.patch("time.sleep"):
            ctx.submit("[prova] ciao", ctx.events.mark(), "pasted")
        self.assertEqual(waits, [10, 60])


def _jsonl(*records) -> str:
    import json
    return "".join(json.dumps(r) + "\n" for r in records)


def _turn_records(rid: str, at: float) -> list[dict]:
    return [{"event": "request", "request_id": rid, "timestamp": at},
            {"event": "route", "request_id": rid, "route": "chat", "route_source": "rule", "elapsed_ms": 83, "timestamp": at + 0.1},
            {"event": "first_content", "request_id": rid, "elapsed_ms": 7685, "timestamp": at + 7.7},
            {"event": "terminal", "request_id": rid, "outcome": "succeeded", "elapsed_ms": 9827, "timestamp": at + 9.8}]


class HostRewritesEvents(unittest.TestCase):
    """The host rewrites events.jsonl every 60 s once it holds events older than 24 h (a new file
    renamed over the old one, shorter by the pruned head): run rd213 missed a CSV answer the host
    had recorded because the suite kept reading from its byte offset into the old file."""

    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "events.jsonl"
        self.old = [{"event": "step", "timestamp": 1000.0 + i, "pad": "x" * 200} for i in range(50)]
        self.path.write_text(_jsonl(*self.old))

    def rewrite(self, *records):
        # Like Store::rewrite: write a temporary file, rename it over events.jsonl (a new inode).
        tmp = self.path.with_name(".rotate-1")
        tmp.write_text(_jsonl(*self.old[40:], *records))
        tmp.replace(self.path)

    def test_a_turn_is_followed_across_a_rewrite_by_its_request_id(self):
        tail = livekit.Tail(self.path)
        since = tail.mark()
        self.rewrite(*_turn_records("f445", since.at + 0.5))
        turn = livekit.follow_request(tail, since, 1, FakeDriver("", []))
        self.assertEqual((turn.request_id, turn.outcome, turn.first_ms, turn.route_source), ("f445", "succeeded", 7685, "rule"))

    def test_after_a_rewrite_only_records_from_the_mark_on_are_read(self):
        tail = livekit.Tail(self.path)
        since = tail.mark()
        self.rewrite({"event": "request", "request_id": "before", "timestamp": since.at - 5},
                     {"event": "request", "request_id": "after", "timestamp": since.at + 1})
        self.assertEqual([r["request_id"] for r in tail.records(since)], ["after"])

    def test_appends_without_a_rewrite_are_read_from_the_offset(self):
        tail = livekit.Tail(self.path)
        since = tail.mark()
        with self.path.open("a") as f:
            f.write(_jsonl({"event": "request", "request_id": "next", "timestamp": since.at + 1}))
        self.assertEqual([r["request_id"] for r in tail.records(since)], ["next"])


class OwnRequestById(unittest.TestCase):
    def test_a_request_claimed_by_an_earlier_step_is_not_taken_again(self):
        path = Path(tempfile.mkdtemp()) / "events.jsonl"
        path.write_text("")
        tail = livekit.Tail(path)
        since = tail.mark()
        path.write_text(_jsonl(*_turn_records("late", since.at + 1), *_turn_records("mine", since.at + 20)))
        claimed = {"late"}
        turn = livekit.follow_request(tail, since, 1, FakeDriver("", []), claimed)
        self.assertEqual(turn.request_id, "mine")
        self.assertIn("mine", claimed)


class AppAnsweredSuiteDidNotSee(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "events.jsonl"
        self.path.write_text("")
        self.ctx = ctx_with(FakeDriver("", []))
        self.ctx.events = livekit.Tail(self.path)

    def test_unseen_when_the_host_has_the_turns_end(self):
        since = self.ctx.events.mark()
        self.path.write_text(_jsonl(*_turn_records("f445", since.at + 1)))
        turn = livekit.Turn(question="q", request_id="f445")
        with self.assertRaises(livekit.Unseen) as e:
            self.ctx.check_unseen(since, turn)
        self.assertIn("the app answered but the suite did not see it", str(e.exception))
        self.assertIn("f445", str(e.exception))
        self.assertEqual(turn.outcome, "succeeded")

    def test_unseen_finds_an_unclaimed_request_after_the_mark(self):
        since = self.ctx.events.mark()
        self.path.write_text(_jsonl(*_turn_records("89cf", since.at + 1)))
        with self.assertRaises(livekit.Unseen):
            self.ctx.check_unseen(since)
        self.assertIn("89cf", self.ctx.claimed)

    def test_no_unseen_when_the_host_never_ended_it(self):
        since = self.ctx.events.mark()
        self.path.write_text(_jsonl(*_turn_records("f445", since.at + 1)[:2]))
        self.ctx.check_unseen(since, livekit.Turn(question="q", request_id="f445"))  # no raise

    def test_send_reports_unseen_not_a_failure(self):
        since_box = {}
        self.ctx.type_in_composer = lambda text: "pasted"
        self.ctx.submit = lambda text, since, how: since_box.setdefault("since", since)
        # follow_request sees nothing in time; the host has the whole turn.
        with mock.patch.object(scenarios, "follow_request", lambda *a, **k: livekit.Turn(question="")), \
                mock.patch("time.sleep"):
            orig = self.ctx.events.mark

            def mark():
                m = orig()
                self.path.write_text(_jsonl(*_turn_records("f445", m.at + 1)))
                return m
            self.ctx.events.mark = mark
            with self.assertRaises(livekit.Unseen):
                self.ctx.send("domanda")

    def test_unseen_is_its_own_status_and_exit_code(self):
        self.assertIn("UNSEEN", livekit.STATUS_ORDER)
        out = Path(tempfile.mkdtemp()) / "report.md"
        livekit.write_report(out, {"started": "now"}, [livekit.Result("csv", "CSV", status="UNSEEN", reason="r")], [])
        self.assertIn("UNSEEN 1", out.read_text())


class PreviousRequestFirst(unittest.TestCase):
    """rd213: long-document gave up while its answer ran; the terminal step then ran in a busy app."""

    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "events.jsonl"
        self.ctx = ctx_with(FakeDriver("", []))
        self.ctx.events = livekit.Tail(self.path)

    def test_the_next_step_waits_for_a_request_left_running(self):
        import time as t
        self.path.write_text(_jsonl(*_turn_records("89cf", t.time())[:2]))
        waits = []

        def wait(check, timeout, every=0.5):
            waits.append(timeout)
            with self.path.open("a") as f:
                f.write(_jsonl(_turn_records("89cf", t.time())[3]))
            return check()
        self.ctx.d.wait = wait
        suite._settle(self.ctx)
        self.assertEqual(waits, [600])
        self.assertEqual(self.ctx.result.checks[-1].label, "waited for the previous request")
        self.assertIn("89cf", self.ctx.claimed)

    def test_requests_from_before_the_run_are_not_waited_for(self):
        self.path.write_text(_jsonl(*_turn_records("old", self.ctx.started_at - 60)[:2]))
        self.ctx.d.wait = lambda *a, **k: self.fail("waited")
        suite._settle(self.ctx)
        self.assertEqual(self.ctx.result.checks, [])


class Foreground(unittest.TestCase):
    """The guard stops only for input the suite did not send (fake clock, fake HID idle)."""

    def driver(self):
        clock = {"now": 1000.0}
        d = livekit.Driver(foreground=True)
        d.clock = lambda: clock["now"]
        d.last_input = 0.0  # clock time of the last HID input
        d.idle_seconds = lambda: clock["now"] - d.last_input
        d.frontmost = lambda: False  # not the real app (it may not be running): each key activates first
        d.run = lambda *a, **kw: (d.own_input.append(clock["now"]) if a[0] in ("key", "activate") else None) or (0, "")
        return d, clock

    def test_its_own_events_never_stop_it(self):
        d, clock = self.driver()
        d.watch()  # the foreground part starts at 1000
        for t in (1001.0, 1010.0, 1030.0):
            clock["now"] = t
            d.key(36)            # the suite posts Return…
            d.last_input = t + 0.2   # …and the system counts an input right after it
            clock["now"] = t + 2.5
            d.watch()

    def test_an_input_long_after_its_own_event_stops_it(self):
        d, clock = self.driver()
        d.watch()
        clock["now"] = 1001.0
        d.key(36)
        d.last_input = 1001.1
        clock["now"] = 1020.0
        d.last_input = 1019.0    # nothing of the suite's near 1019
        with self.assertRaisesRegex(livekit.PersonBack, "did not send"):
            d.watch()

    def test_input_before_the_run_does_not_count(self):
        d, clock = self.driver()
        d.last_input = 990.0     # before the foreground part began (the preflight judged that)
        d.watch()

    def test_a_launch_counts_as_its_own(self):
        d, clock = self.driver()
        d.watch()
        clock["now"] = 1005.0
        d.mark_own()
        d.last_input = 1007.0
        clock["now"] = 1012.0
        d.watch()

    def test_background_runs_never_check(self):
        d = livekit.Driver(foreground=False)
        with mock.patch.object(d, "idle_seconds", side_effect=AssertionError("checked")):
            self.assertEqual(d.wait(lambda: "ok", 1), "ok")

    def test_refused_unless_the_mac_was_idle(self):
        d = livekit.Driver(foreground=True)
        opts = scenarios.Options(foreground=True, idle_min_s=600)
        with mock.patch.object(d, "idle_seconds", return_value=42.0), mock.patch.object(livekit.Driver, "run", return_value=(0, "yes")), \
                mock.patch.object(livekit.Driver, "app_pids", return_value=[]):
            reasons = suite.preflight(d, ctx_with(d), opts)
        self.assertTrue(any("nobody at the Mac" in r for r in reasons), reasons)


@unittest.skipUnless(sys.platform == "darwin" and livekit.TOOL.exists(), "needs the built driver (tests/live/run.sh)")
class PasteboardRoundTrip(unittest.TestCase):
    """On a private pasteboard (LIVE_PASTEBOARD), never the person's."""

    def tool(self, *args):
        env = dict(__import__("os").environ, LIVE_PASTEBOARD=f"earendel-live-test-{id(self)}")
        return livekit.subprocess.run([str(livekit.TOOL), *args], capture_output=True, text=True, env=env).stdout.strip()

    def test_one_driver_process_answers_every_command_with_its_time(self):
        d = livekit.Driver()
        try:
            self.assertEqual(d.run("trusted", pid=False)[1] in ("yes", "no"), True)
            code, out = d.run("bogus", pid=False)
            self.assertEqual(code, 2)
            proc = d._proc
            d.reset()
            self.assertEqual(float(d.run("idle", pid=False)[1]) >= 0, True)
            self.assertIs(d._proc, proc)
            self.assertEqual([c for c, _, _ in d.lookups], ["idle"])
            self.assertTrue(all(ms >= 0 for _, ms, _ in d.lookups))
        finally:
            d.close()

    def test_put_back_exactly_unless_the_person_copied_since(self):
        saved = Path(tempfile.mkdtemp()) / "pb.plist"
        self.tool("pasteboard-text", "testo della persona: perché")
        self.tool("pasteboard-save", str(saved))
        change = self.tool("pasteboard-text", "[prova] incollato")
        self.assertTrue(self.tool("pasteboard-restore", str(saved), change).startswith("restored 1"))
        self.tool("pasteboard-text", "copiato dalla persona nel frattempo")
        self.assertTrue(self.tool("pasteboard-restore", str(saved), change).startswith("kept"))


class DryRun(unittest.TestCase):
    def test_quick_dry_run_touches_nothing_and_reports(self):
        out = Path(tempfile.mkdtemp())
        argv = ["suite.py", "--dry-run", "--quick", "--report-dir", str(out)]
        with mock.patch.object(sys, "argv", argv), mock.patch("time.sleep"), contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(livekit.subprocess, "run", wraps=livekit.subprocess.run) as run:
            code = suite.main()
        self.assertEqual(code, 0)
        tool_calls = [c for c in run.call_args_list if str(livekit.TOOL) in str(c)]
        self.assertEqual(tool_calls, [])
        report = next(out.glob("*-dry/report.md")).read_text()
        for name, title, quick, _ in scenarios.SCENARIOS:
            self.assertEqual(quick, title in report, title)
        self.assertIn("Cleanup", report)


def inventory_ids(part: str) -> list[str] | None:
    """The row IDs of one part of output/final26-inventario.md, from this checkout or the main one
    (output/ is not in git); None when neither has it."""
    import subprocess
    common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=livekit.ROOT,
                            capture_output=True, text=True).stdout.strip()
    for root in (livekit.ROOT, Path(common).parent if common else livekit.ROOT):
        path = root / "output" / "final26-inventario.md"
        if path.is_file():
            text = path.read_text()
            section = re.search(rf"^## {part}\..*?(?=^## )", text, re.M | re.S)  # not «Righe di A-F da rivedere»
            return re.findall(rf"^\| ({part}-\d{{3}}) \|", section.group(0) if section else "", re.M)
    return None


class ApprovalRestore(unittest.TestCase):
    """F-070 leaves the approval keys of arc-settings.json exactly as it found them."""

    def test_written_back_when_the_ui_did_not(self):
        import json
        from inventory_parts import common_cf as cm
        home = Path(tempfile.mkdtemp())
        path = home / "arc-settings.json"
        path.write_text(json.dumps({"allow_commands": ["[\"python3\",\"main.py\"]"], "numbers": {"x": 1}}))
        with mock.patch.object(cm, "SUPPORT", home):
            before = cm.approval_snapshot()
            path.write_text(json.dumps({"approval_mode": "always", "allow_commands": ["[\"python3\",\"main.py\"]", "[\"ls\"]"],
                                        "numbers": {"x": 2}}))
            said = cm.approval_restore(before)
            after = json.loads(path.read_text())
        self.assertNotIn("approval_mode", after)
        self.assertEqual(after["allow_commands"], ["[\"python3\",\"main.py\"]"])
        self.assertEqual(after["numbers"], {"x": 2})
        self.assertIn("written back", said)
        with mock.patch.object(cm, "SUPPORT", home):
            self.assertIn("back as they were", cm.approval_restore(before))


class InventoryParts(unittest.TestCase):
    """Each part of the live inventory has exactly the inventory's rows, in order (A-001…A-120, E-001…E-050)."""

    def check(self, part: str, count: int):
        import importlib
        rows = importlib.import_module(f"inventory_parts.part_{part.lower()}").CHECKS
        ids = [r.id for r in rows]
        self.assertEqual(ids, [f"{part}-{i:03d}" for i in range(1, count + 1)])
        self.assertTrue(all(r.title and callable(r.run) for r in rows))
        listed = inventory_ids(part)
        if listed is not None:
            self.assertEqual(ids, listed)

    def test_part_a(self):
        self.check("A", 120)

    def test_part_e(self):
        self.check("E", 50)


class InventoryPartB(unittest.TestCase):
    """Part B of the live inventory has one check per inventory row, in order, nothing else."""

    @staticmethod
    def inventory_ids(letter: str) -> list[str] | None:
        # output/ is not in git: the inventory lives in the main checkout, beside the worktrees.
        common = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=livekit.ROOT, capture_output=True, text=True).stdout.strip()
        for root in (livekit.ROOT, (livekit.ROOT / common).resolve().parent if common else livekit.ROOT):
            path = root / "output" / "final26-inventario.md"
            if path.is_file():
                section = path.read_text().split(f"\n## {letter}. ", 1)[1].split("\n## ", 1)[0]
                return re.findall(rf"^\| ({letter}-\d{{3}}) \|", section, re.M)
        return None

    def test_part_b_has_exactly_the_inventory_rows(self):
        import inventory
        rows = inventory.load("B")
        ids = [r.id for r in rows]
        self.assertEqual(ids, [f"B-{i:03d}" for i in range(1, 174)])
        self.assertTrue(all(r.title and callable(r.run) for r in rows))
        expected = self.inventory_ids("B")
        if expected is None:
            self.skipTest("output/final26-inventario.md is not on this Mac")
        self.assertEqual(ids, expected)


class ApprovalRestore(unittest.TestCase):
    """F-070 leaves the approval keys of arc-settings.json exactly as it found them."""

    def test_written_back_when_the_ui_did_not(self):
        import json
        from inventory_parts import common_cf as cm
        home = Path(tempfile.mkdtemp())
        path = home / "arc-settings.json"
        path.write_text(json.dumps({"allow_commands": ["[\"python3\",\"main.py\"]"], "numbers": {"x": 1}}))
        with mock.patch.object(cm, "SUPPORT", home):
            before = cm.approval_snapshot()
            path.write_text(json.dumps({"approval_mode": "always", "allow_commands": ["[\"python3\",\"main.py\"]", "[\"ls\"]"],
                                        "numbers": {"x": 2}}))
            said = cm.approval_restore(before)
            after = json.loads(path.read_text())
        self.assertNotIn("approval_mode", after)
        self.assertEqual(after["allow_commands"], ["[\"python3\",\"main.py\"]"])
        self.assertEqual(after["numbers"], {"x": 2})
        self.assertIn("written back", said)
        with mock.patch.object(cm, "SUPPORT", home):
            self.assertIn("back as they were", cm.approval_restore(before))


class InventoryParts(unittest.TestCase):
    """Each inventory part has one check per row of output/final26-inventario.md, in order. The
    inventory lives in the main checkout's output/ (not in git): compared when found, otherwise
    the IDs are checked for gaps and duplicates only."""

    PARTS = ("C", "F")

    @staticmethod
    def inventory() -> str | None:
        import subprocess
        here = Path(__file__).resolve().parents[1]
        common = subprocess.run(["git", "-C", str(here), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                capture_output=True, text=True).stdout.strip()
        for root in (here, Path(common).parent if common else here):
            path = root / "output" / "final26-inventario.md"
            if path.is_file():
                return path.read_text()
        return None

    def test_each_part_has_exactly_the_inventory_ids(self):
        import importlib
        text = self.inventory()
        for part in self.PARTS:
            ids = [row.id for row in importlib.import_module(f"inventory_parts.part_{part.lower()}").CHECKS]
            self.assertEqual(len(ids), len(set(ids)), part)
            self.assertEqual(ids, [f"{part}-{i:03d}" for i in range(1, len(ids) + 1)], part)
            if text is not None:
                expected = list(dict.fromkeys(re.findall(rf"^\| ({part}-\d{{3}}) \|", text, re.M)))
                self.assertEqual(ids, expected, part)

    def test_every_row_has_a_title_and_a_check(self):
        import importlib
        for part in self.PARTS:
            for row in importlib.import_module(f"inventory_parts.part_{part.lower()}").CHECKS:
                self.assertTrue(row.title.strip() and callable(row.run), row.id)


def _inventory_file() -> Path | None:
    """output/final26-inventario.md, in this checkout or in the main one (output/ is not tracked)."""
    root = Path(__file__).resolve().parents[1]
    places = [root / "output" / "final26-inventario.md"]
    common = subprocess.run(["git", "-C", str(root), "rev-parse", "--git-common-dir"], capture_output=True, text=True).stdout.strip()
    if common:
        places.append((root / common).resolve().parent / "output" / "final26-inventario.md")
    return next((p for p in places if p.is_file()), None)


class InventoryPartG(unittest.TestCase):
    def setUp(self):
        import inventory
        self.inventory = inventory
        self.rows = inventory.load("G")

    def test_one_check_per_g_row_in_order(self):
        ids = [r.id for r in self.rows]
        self.assertEqual(ids, sorted(set(ids)))
        self.assertTrue(all(re.fullmatch(r"G-\d{3}", i) for i in ids), ids)
        found = _inventory_file()
        if found is None:
            self.skipTest("output/final26-inventario.md is not on this Mac")
        expected = re.findall(r"^\| (G-\d{3}) \|", found.read_text(), re.M)
        self.assertEqual(ids, expected)

    def test_every_row_runs_dry_and_says_a_status(self):
        out = Path(tempfile.mkdtemp())
        d = livekit.Driver(dry=True)
        ctx = scenarios.Ctx(d=d, opts=scenarios.Options(dry=True), run_dir=out, run_id="ig", rng=random.Random(3))
        with mock.patch("time.sleep"), mock.patch.object(livekit.subprocess, "run", wraps=livekit.subprocess.run) as run:
            for row in self.rows:
                ctx.result = livekit.Result(name=row.id, title=row.title)
                status, evidence = row.run(ctx)
                self.assertIn(status, ("PASS", "NOT_RUN", "CHANGED"), f"{row.id}: {status} {evidence}")
                if status == "NOT_RUN":
                    self.assertTrue(evidence.strip(), row.id)
        self.assertEqual([c for c in run.call_args_list if str(livekit.TOOL) in str(c)], [])


if __name__ == "__main__":
    unittest.main()
