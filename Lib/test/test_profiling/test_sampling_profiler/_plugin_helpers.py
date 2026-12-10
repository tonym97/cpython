"""Plugins and fixtures shared by the plugin framework tests."""

import argparse
import contextlib
import pathlib
import sys
import types
import unittest

from profiling.sampling.plugins import (
    GeckoContribution,
    GeckoSeries,
    PluginPanel,
    PluginRecord,
    SamplingPlugin,
    Segment,
)
from profiling.sampling.plugins import registry as plugin_registry


class FakePanel(PluginPanel):
    panel_modes = ("counts", "health")
    key_bindings = (("z", "zero the counts"),)

    def __init__(self):
        super().__init__()
        self.events = []
        self.samples = []
        self.keys = []
        self.version = 0

    def handle_key(self, key):
        super().handle_key(key)
        self.keys.append(key)
        if key == "z":
            self.events.clear()

    def ingest(self, event_type, payload):
        self.events.append((event_type, payload))
        self.version += 1

    def observe_sample(self, stack_frames, timestamp_ns):
        self.samples.append(timestamp_ns)

    def render_lines(self, mode, width):
        if mode == "health":
            return ["healthy"]
        return [
            [Segment("events ", "header"), Segment(str(len(self.events)), "samples")],
            f"mode={mode} width={width}",
        ]


class FakePlugin(SamplingPlugin):
    plugin_id = "fake_plugin"

    @classmethod
    def default_config(cls):
        return {"rate": 5, "flag": False}

    @classmethod
    def register_cli_options(cls, parser):
        parser.add_argument("--fake-plugin-rate", type=int, default=argparse.SUPPRESS)
        parser.add_argument("--fake-plugin-flag", action="store_true", default=False)

    @classmethod
    def extract_cli_config(cls, args):
        config = {}
        if getattr(args, "fake_plugin_rate", None) is not None:
            config["rate"] = args.fake_plugin_rate
        if getattr(args, "fake_plugin_flag", False):
            config["flag"] = True
        return config

    def run_helper(self, emit):
        emit("tick", {"rate": self.config["rate"]})

    def target_environment(self):
        return {"FAKE_PLUGIN": "1"}

    def create_panel(self):
        return FakePanel()

    def summarize(self, records):
        return [f"{len(records)} records, first {records[0].event_type}"]

    def gecko_contribution(self, records, clock):
        contribution = GeckoContribution()
        track = contribution.add_track("fake events", process_name="Fake")
        graph = contribution.add_graph(
            "fake rate", [GeckoSeries("rate", "Rate", "green", "decimal")],
            process_name="Fake", schema_name="FakeRate")
        for record in records:
            if record.event_type != "tick":
                continue
            start = clock.to_ms(record.payload["t_utc_ns"])
            track.add_marker("tick", start, start + 1.0, {"type": "FakeTick"})
            graph.add_point(start - 1.0, start, {"rate": record.payload["rate"]})
            contribution.add_thread_marker(
                record.payload["tid"], "tick on thread", start, None, {"type": "FakeTick"})
        contribution.marker_schemas.append({
            "name": "FakeTick",
            "display": ["marker-chart"],
            "fields": [{"key": "note", "label": "Note", "format": "number"}],
            "graphs": [{"key": "rate", "color": "lightblue"}],
        })
        return contribution


FAKES_PACKAGE = "test_plugins_fakes"
FAKE_ID = FAKES_PACKAGE + ".fake"


@contextlib.contextmanager
def _broken_plugin_module(tmp, message):
    """A real package on disk whose plugin module raises at import; yields its dotted name."""
    package = pathlib.Path(tmp, "broken_plugin_pkg")
    package.mkdir()
    package.joinpath("__init__.py").write_text("")
    package.joinpath("boom.py").write_text(f"raise RuntimeError({message!r})\n")
    name = "broken_plugin_pkg.boom"
    sys.path.insert(0, tmp)
    try:
        yield name
    finally:
        sys.path.remove(tmp)
        for key in list(sys.modules):
            if key.startswith("broken_plugin_pkg"):
                del sys.modules[key]
        plugin_registry._LOAD_ERRORS.pop(name, None)


def _install_module(name, **attrs):
    """Register ``name`` (dotted, under FAKES_PACKAGE) as an importable module."""
    if FAKES_PACKAGE not in sys.modules:
        package = types.ModuleType(FAKES_PACKAGE)
        package.__path__ = []
        sys.modules[FAKES_PACKAGE] = package
    module = types.ModuleType(name)
    module.__dict__.update(attrs)
    sys.modules[name] = module
    plugin_registry._LOADED.pop(name, None)
    return module


def _records(plugin_id, *events):
    return [PluginRecord(plugin_id, event_type, payload) for event_type, payload in events]


class PluginTestCase(unittest.TestCase):
    def setUp(self):
        self._saved_modules = dict(sys.modules)
        self._saved_loaded = dict(plugin_registry._LOADED)
        self.plugin_module = _install_module(FAKE_ID, PLUGIN=FakePlugin)
        self.addCleanup(self._restore)

    def _restore(self):
        for name in set(sys.modules) - set(self._saved_modules):
            del sys.modules[name]
        plugin_registry._LOADED.clear()
        plugin_registry._LOADED.update(self._saved_loaded)
