"""Tests for plugin panels in the live collector.

The plugins are defined in ``_plugin_helpers``; no helper process runs.
"""

import unittest
from unittest import mock

from test.support import requires
from test.support.import_helper import import_module

# Only run these tests if curses is available
requires("curses")
curses = import_module("curses")

from profiling.sampling.live_collector import LiveStatsCollector, MockDisplay

from ._plugin_helpers import FAKE_ID, FakePanel, FakePlugin, PluginTestCase
from .mocks import MockFrameInfo, MockInterpreterInfo, MockThreadInfo


class TestLiveCollector(PluginTestCase):
    def _collector(self, plugins):
        return LiveStatsCollector(1000, plugins=plugins)

    def test_panels_from_plugin_instances(self):
        plugin = FakePlugin({})
        collector = self._collector([plugin])
        self.assertTrue(collector.accepts_plugin_events)
        self.assertTrue(collector.accepts_sample_timestamp)
        self.assertTrue(collector.show_plugin_panel)
        plugin_id, panel = collector._get_current_plugin()
        self.assertEqual(plugin_id, "fake_plugin")
        self.assertIsInstance(panel, FakePanel)
        collector.collect_plugin_event("fake_plugin", "tick", {"i": 1})
        self.assertEqual(panel.events, [("tick", {"i": 1})])
        self.assertEqual(collector.current_plugin_mode_idx, 0)
        collector._cycle_plugin_mode()
        self.assertEqual(collector.current_plugin_mode_idx, 1)
        collector._cycle_plugin_mode()
        self.assertEqual(collector.current_plugin_mode_idx, 0)

    def test_panel_created_for_events_from_unlisted_plugin(self):
        collector = self._collector(None)
        self.assertFalse(collector.show_plugin_panel)
        collector.collect_plugin_event(FAKE_ID, "tick", {})
        plugin_id, panel = collector._get_current_plugin()
        self.assertEqual(plugin_id, FAKE_ID)
        self.assertEqual(len(panel.events), 1)
        collector.collect_plugin_event("unknown_plugin", "tick", {})
        self.assertEqual(collector.plugin_order, [FAKE_ID])

    def test_observe_sample_gets_unwind_timestamp(self):
        collector = self._collector([FakePlugin({})])
        _, panel = collector._get_current_plugin()
        frames = [MockInterpreterInfo(0, [MockThreadInfo(1, [MockFrameInfo("f.py", 1, "func")])])]
        collector.collect(frames, timestamp_us=123_456)
        self.assertEqual(panel.samples, [123_456_000])
        collector.collect(frames)
        self.assertEqual(len(panel.samples), 2)
        self.assertGreater(panel.samples[1], panel.samples[0])

    def test_keys_reach_the_panel_after_the_tui(self):
        display = MockDisplay(height=40, width=160)
        collector = LiveStatsCollector(1000, pid=1, display=display, plugins=[FakePlugin({})])
        _, panel = collector._get_current_plugin()
        panel.ingest("tick", {})
        collector.show_plugin_panel = False  # hidden panels still follow the keys
        for ch in (ord("x"), ord("z"), ord("p"), 27):
            display.simulate_input(ch)
            collector._handle_input()
        self.assertEqual(panel.keys, ["x", "z", "p", None])
        self.assertEqual(panel.events, [])       # the panel's own z binding
        self.assertTrue(collector.paused)        # and the TUI still handled p

    def test_panel_trends_follow_the_tui_tracker(self):
        from profiling.sampling.live_collector.trend_tracker import TrendTracker

        display = MockDisplay(height=40, width=160)
        collector = LiveStatsCollector(1000, pid=1, display=display, plugins=[FakePlugin({})])
        collector._initialize_widgets({})
        _, panel = collector._get_current_plugin()
        # No tracker yet: trends are on, as the tracker starts.
        collector.plugin_panel.render(0, 160, height=40)
        self.assertTrue(panel.trends_enabled)
        collector._trend_tracker = TrendTracker({}, enabled=True)
        display.simulate_input(ord("x"))
        collector._handle_input()
        self.assertFalse(collector._trend_tracker.enabled)
        self.assertTrue(panel.trends_enabled)    # unchanged until the next render
        collector.plugin_panel.render(0, 160, height=40)
        self.assertFalse(panel.trends_enabled)
        # A panel that is out of step is corrected by the render as well.
        panel.trends_enabled = True
        collector.plugin_panel.render(0, 160, height=40)
        self.assertFalse(panel.trends_enabled)

    def test_help_and_filter_keys_stay_with_the_tui(self):
        display = MockDisplay(height=40, width=160)
        collector = LiveStatsCollector(1000, pid=1, display=display, plugins=[FakePlugin({})])
        _, panel = collector._get_current_plugin()
        # h opens the help screen; the next key closes it; neither reaches the panel.
        for ch in (ord("h"), ord("z")):
            display.simulate_input(ch)
            collector._handle_input()
        self.assertFalse(collector.show_help)
        self.assertEqual(panel.keys, [])
        # `/` is a command and reaches the panel; what is typed into the
        # filter prompt afterwards stays in the prompt.
        for ch in (ord("/"), ord("z"), ord("x"), 27):
            display.simulate_input(ch)
            collector._handle_input()
        self.assertEqual(panel.keys, ["/"])

    def test_help_lists_panel_keys(self):
        display = MockDisplay(height=50, width=120)
        collector = LiveStatsCollector(1000, pid=1, display=display, plugins=[FakePlugin({})])
        collector._initialize_widgets({})
        display.simulate_input(ord("h"))
        collector._handle_input()
        self.assertTrue(collector.show_help)
        collector._update_display()
        text = "\n".join(text for text, _ in display.buffer.values())
        self.assertIn("Plugin keys (fake_plugin):", text)
        self.assertIn("zero the counts", text)
        # Next to the TUI's own plugin keys, not at the end of the screen.
        self.assertLess(text.index("Cycle plugin mode"), text.index("zero the counts"))
        self.assertLess(text.index("zero the counts"), text.index("Control:"))

    def test_help_keeps_its_top_on_a_short_terminal(self):
        display = MockDisplay(height=24, width=120)
        collector = LiveStatsCollector(1000, pid=1, display=display, plugins=[FakePlugin({})])
        collector._initialize_widgets({})
        collector.show_help = True
        collector._update_display()
        text = "\n".join(text for text, _ in display.buffer.values())
        self.assertIn("Tachyon Profiler - Interactive Commands", text)
        self.assertIn("Plugin keys (fake_plugin):", text)

    def test_footer_hides_plugin_keys_without_plugins(self):
        display = MockDisplay(height=50, width=200)
        collector = LiveStatsCollector(1000, pid=1, display=display)
        collector._initialize_widgets(collector._setup_colors())
        collector.footer_widget.render(48, 200)
        text = "\n".join(text for text, _ in display.buffer.values())
        self.assertIn("'x':trends ←→:thread", text)
        for key in ("'g':panel", "'n':plugin", "'m':mode"):
            self.assertNotIn(key, text)

    def test_footer_names_the_panel_keys(self):
        display = MockDisplay(height=50, width=200)
        collector = LiveStatsCollector(1000, pid=1, display=display, plugins=[FakePlugin({})])
        collector._initialize_widgets(collector._setup_colors())

        def footer():
            display.clear()
            collector.footer_widget.render(48, 200)
            return "\n".join(text for text, _ in display.buffer.values())

        # No label in the binding: the description's first word.
        self.assertIn("'g':panel 'n':plugin 'm':mode 'z':zero ←→:thread", footer())
        display.simulate_input(ord("g"))      # panel hidden: its keys leave the footer
        collector._handle_input()
        self.assertNotIn("'z':zero", footer())
        collector.show_plugin_panel = True
        panel = collector.plugin_panels["fake_plugin"]
        with mock.patch.object(type(panel), "key_bindings", (("z", "zero the counts", "reset"),)):
            self.assertIn("'z':reset ←→:thread", footer())

    def test_plugins_area_grows_with_the_terminal(self):
        from profiling.sampling.live_collector.widgets import PluginPanelWidget
        from profiling.sampling.live_collector.constants import PLUGIN_PANEL_HEIGHT

        class Display:
            def __init__(self):
                self.rows = {}

            def get_attr(self, name):
                return 0

            def add_str(self, line, col, text, attr=0):
                self.rows.setdefault(line, []).append((col, text, attr))

        class TallPanel(FakePanel):
            def render_lines(self, mode, width):
                return [f"row {i} of {self.max_lines}" for i in range(40)]

        collector = self._collector([FakePlugin({})])
        # 30 rows hold header, footer, three CPU rows and the 12-line area.
        self.assertEqual(collector.plugin_panel_height(30), PLUGIN_PANEL_HEIGHT)
        self.assertEqual(collector.plugin_panel_height(60), 20)       # a third
        self.assertEqual(collector.plugin_panel_height(24), 8)        # shrinks to fit
        self.assertEqual(collector.plugin_panel_height(12), 3)        # never below title + 2
        plugin_id, _ = collector._get_current_plugin()
        collector.plugin_panels[plugin_id] = TallPanel()
        display = Display()
        widget = PluginPanelWidget(display, {}, collector)
        # 30 rows: the 12-line area, 11 panel lines, and the panel was told so.
        self.assertEqual(widget.render(0, 60, height=30), 12)
        self.assertEqual(display.rows[1][0][1], "row 0 of 11")
        # 24 rows: 8 lines, 7 for the panel, nothing drawn past them.
        display.rows.clear()
        self.assertEqual(widget.render(0, 60, height=24), 8)
        self.assertEqual(display.rows[1][0][1], "row 0 of 7")
        self.assertEqual(len(display.rows), 8)
        # 60 rows: a third of the terminal, 19 panel lines.
        display.rows.clear()
        self.assertEqual(widget.render(0, 60, height=60), 20)
        self.assertEqual(display.rows[1][0][1], "row 0 of 19")
        self.assertEqual(len(display.rows), 20)

    def test_widget_renders_panel_lines(self):
        from profiling.sampling.live_collector.widgets import PluginPanelWidget

        class Display:
            def __init__(self):
                self.rows = {}

            def get_attr(self, name):
                return 0

            def add_str(self, line, col, text, attr=0):
                self.rows.setdefault(line, []).append((col, text, attr))

        collector = self._collector([FakePlugin({})])
        _, panel = collector._get_current_plugin()
        panel.ingest("tick", {})
        display = Display()
        widget = PluginPanelWidget(display, {"normal_header": 7, "color_samples": 3}, collector)
        end = widget.render(0, 60)
        self.assertEqual(end, 3)  # title + two panel lines
        self.assertIn("Plugin [fake_plugin] (COUNTS)", display.rows[0][0][1])
        self.assertEqual([(c, s) for c, s, _ in display.rows[1]][:2], [(0, "events "), (7, "1")])
        self.assertEqual(display.rows[1][0][2], 7)  # header style
        self.assertEqual(display.rows[1][1][2], 3)  # samples style
        self.assertEqual(display.rows[2][0][1], "mode=counts width=60")

        collector._cycle_plugin_mode()
        display.rows.clear()
        widget.render(0, 60)
        self.assertEqual(display.rows[1][0][1], "healthy")

        empty = self._collector(None)
        widget = PluginPanelWidget(display, {}, empty)
        display.rows.clear()
        self.assertEqual(widget.render(0, 60), 1)
        self.assertEqual(display.rows[0][0][1], "No plugins active.")


if __name__ == "__main__":
    unittest.main()
