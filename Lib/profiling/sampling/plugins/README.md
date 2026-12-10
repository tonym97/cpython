# Plugin Architecture (`profiling.sampling`)

The plugin system lets external data sources render alongside the
sampling profiler's CPU profile: live in the TUI, persisted next to binary
captures, replayed from them, summarised as text, and exported to the Firefox
Profiler. The core sampler (`SampleProfiler`) knows nothing about any
provider; a plugin supplies a helper process that emits events and renderers
that turn those events into output.

---

## Flow

One plugin, one helper process, one collector method; the collector in use
decides where the events end up:

```
   python -m profiling.sampling run|attach --plugin <id> ...
                        |
                        v
               +-----------------+
               |       CLI       |   resolve <id>, build the plugin,
               +--------+--------+   start the target (run) or attach
                        |
                        v
               +-----------------+    spawns    +----------------+
               | SampleProfiler  |------------->| helper process |---> watches
               |                 |<-------------|  (per plugin)  |     the target
               +--------+--------+  JSON lines  +----------------+
                        |           on stdout
                        | reader thread, bounded queue,
                        | drained after each CPU sample
                        v
       collector.collect_plugin_event(plugin_id, event_type, payload)
                        |
        +---------------+---------------+---------------+
        v               v               v               v
   +---------+     +---------+     +---------+     +---------+
   |  live   |     | binary  |     |  gecko  |     |  other  |
   +----+----+     +----+----+     +----+----+     +----+----+
        v               v               v               v
    TUI panel     .pluginchunks    Firefox          text
     (g/n/m)     sidecar, replay   Profiler        summary
```

The steps in detail:

1. The CLI enables plugins with repeatable `--plugin <id>`; `<id>` is an id
   an installed package registers in the `profiling.sampling.plugins` entry
   point group, or an importable dotted module path (it must contain a dot,
   so a top-level module is not taken for an id). The profiler ships no
   plugins of its own. An unknown id is a parse error that
   lists the known ids and, when the id named a module or entry point that
   raised while loading, the exception text. The CLI instantiates each
   plugin class with its resolved configuration (`default_config` merged
   with the plugin's own command line options). With `--subprocesses`, each
   child profiler is started with the same `--plugin` ids and the tokens
   that reproduce the parent's values of their options.
2. `SampleProfiler` adds `target_pid` to each plugin's config and creates one
   `HelperProcess` per plugin with `HelperProcess.for_plugin(plugin)`: it
   runs the plugin's native `helper_command` when it has one, otherwise
   `python -m profiling.sampling.plugins --plugin <id> --config-json <config>`,
   which instantiates the plugin with that config (so the helper sees
   `target_pid`) and runs its `run_helper`.
3. The helper writes JSON lines `{"v": 1, "plugin", "event_type", "payload"}`
   on stdout (`v` is `PROTOCOL_VERSION`; a record whose `v` differs from it is
   reported once as a `health` warning and still delivered; records without
   `v` are version 1). A reader thread parses them into a bounded queue; the
   sampling loop drains the queue after each sample without blocking.
4. Events reach the collector through `collect_plugin_event(plugin_id,
   event_type, payload)`, the one method of the collector contract. Every
   collector has it; those that store or render events set
   `accepts_plugin_events = True`. For the others the
   sampler buffers events in a `PluginRecordBuffer` and the CLI prints each
   plugin's `summarize` lines after the CPU output.
5. In live mode `LiveStatsCollector` keeps one `PluginPanel` per plugin
   (from `create_panel`), routes events to `panel.ingest` and renders
   `render_lines` in the plugin panel. It calls `observe_sample(stack_frames,
   timestamp_ns)` for every CPU sample, with the sampler's unwind-start time,
   so a panel can attribute its events to Python frames.
6. In binary mode `BinaryCollector` appends events to
   `<binary>.pluginchunks`; `replay_sidecar_to_sink` reads them back into a
   collector that accepts plugin events, and `replay` into any other format
   prints the summary instead.
7. The gecko (Firefox Profiler) collector stores events and, at export, asks
   each plugin for a `GeckoContribution`: marker-only tracks, markers on
   existing CPU threads, and graph tracks, which it turns into Firefox
   Profiler threads, markers and marker schemas on the CPU timeline. Plugin
   times are wall-clock nanoseconds; a `PluginClock` maps them to profile
   time from a `{utc_ns, monotonic_ns}` pair read at one instant, taken from
   the plugin's `metadata` record or measured by the collector.
8. For `run`, the CLI merges each plugin's `target_environment` into the
   target's environment before launching it.

---

## Modules

- `base.py`: `SamplingPlugin` base class.
- `panel.py`: `PluginPanel` base class for live panels, `Segment`, and
  `iter_thread_frames` / `frame_location` for reading samples.
- `records.py`: the wire format (`PROTOCOL_VERSION`, `encode_record`,
  `decode_record`), `PluginRecord`, `PluginRecordBuffer`.
- `registry.py`: plugin lookup (entry points, then dotted module import)
  and `make_plugin`.
- `helper_process.py`: `HelperProcess`, the profiler's handle on one helper
  subprocess: the command to run (`for_plugin`), reader threads, a bounded
  event queue, and helper exit reported as a `health` event with the stderr
  tail.
- `__main__.py`: the in-Python helper process; runs `run_helper` and exits.
- `chunks.py`: sidecar writer/reader (`.pluginchunks`, `TCHUNK1` header,
  JSON lines).
- `replay.py`: replays sidecar records into a collector.
- `summary.py`: `summary_lines` for outputs without a live panel or sidecar.
- `gecko.py`: `PluginClock` and the `GeckoContribution` dataclasses.

The package root exports what a plugin author needs: `SamplingPlugin`,
`PluginPanel`, `Segment`, `iter_thread_frames`, `frame_location`,
`line_text`, `PluginRecord`, `PROTOCOL_VERSION`, and the gecko names. The
profiler's own machinery (registry, helper process, sidecar, replay,
summary) is imported from its submodule.

---

## Plugin API

A plugin module exposes a `SamplingPlugin` subclass as `PLUGIN`. Every
method has a default, so a plugin implements only what it provides.

```python
import time

from profiling.sampling.plugins import SamplingPlugin, PluginPanel

class CounterPanel(PluginPanel):
    panel_modes = ("counters",)

    def __init__(self):
        super().__init__()
        self.latest = {}

    def ingest(self, event_type, payload):
        if event_type == "counters":
            self.latest = payload

    def render_lines(self, mode, width):
        return [f"{name}: {value}" for name, value in self.latest.items()]

class CounterPlugin(SamplingPlugin):
    plugin_id = "counters"

    @classmethod
    def default_config(cls):
        return {"interval_ms": 250}

    def run_helper(self, emit):
        pid = self.config["target_pid"]
        while True:
            emit("counters", read_counters(pid))  # the plugin's own code
            time.sleep(self.config["interval_ms"] / 1000)

    def create_panel(self):
        return CounterPanel()

PLUGIN = CounterPlugin
```

`SamplingPlugin`:

| member | purpose |
|---|---|
| `plugin_id` | the id in every event record; an entry-point plugin is named by it with `--plugin` |
| `default_config()` (classmethod) | default helper and panel configuration |
| `register_cli_options(parser)` (classmethod) | plugin options on `run` and `attach`, registered when the plugin is named with `--plugin` |
| `extract_cli_config(args)` (classmethod) | config overrides taken from the parsed options |
| `config` | the resolved configuration; the sampler adds `target_pid` |
| `helper_command()` | argv of a native helper speaking the event protocol, or `None` to run `run_helper` in a Python helper process |
| `run_helper(emit)` | in-Python helper body; call `emit(event_type, payload)` per event, return when finished |
| `target_environment()` | environment for targets started by `run` |
| `create_panel()` | a `PluginPanel` for the live TUI, or `None` |
| `summarize(records)` | text lines for non-live formats and `replay`, or `None` for a generic event count |
| `gecko_contribution(records, clock)` | a `GeckoContribution` for the Firefox Profiler export, or `None` |

`records` are `PluginRecord(plugin_id, event_type, payload)` instances.

`PluginPanel`:

- `panel_modes`: tuple of panel names cycled with `m`.
- `ingest(event_type, payload)`.
- `render_lines(mode, width)`: one entry per line, either a string or a list
  of `Segment(text, style)` (plain `(text, style)` tuples are accepted).
  Styles map onto the TUI colour scheme so panels match the CPU table:
  `header` and `sorted` (column headers), `good`, `warn`, `hot` (green,
  yellow, red), `cyan`, `magenta`, `func`, `file`, `samples`, `trend_up`,
  `trend_down`, `bold`, `dim`, `normal`. Unknown styles render normally.
- `handle_key(key)`: called on every panel with every key the live TUI
  receives, after the TUI has acted on it, whether or not the panel is shown
  or its plugin is the current one, so hidden panels keep their state. `key`
  is the character, or `None` for arrows. The TUI's own keys cannot be
  overridden, only followed: a panel can reset its cumulative state on `r`
  the way the CPU table does.
- `key_bindings`: `(key, description)` or `(key, description, label)` tuples
  for the panel's own keys. The description appears on the help screen (`h`)
  under the plugin's name, next to the TUI's plugin keys, and the label (one
  word; default: the description's first word) tags the key in the footer
  (`'e':collapse`) while the panel is shown. Keep the description to one
  short line; the help screen does not wrap.
- `max_lines`: the number of plugin lines the TUI will draw, set before
  every render, so a panel can size its tables.
- `trends_enabled`: the TUI sets it before every render from its trend
  toggle (`x`), so panels and the CPU table always agree.
  `trend_style(key, metric, value, fallback, version)` tracks a
  numeric cell across renders and returns the trend style when it moved and
  trends are on; `version` is a counter the panel bumps when new data lands,
  so the colour holds between data arrivals like the CPU table's.
- `observe_sample(stack_frames, timestamp_ns)`: called for every CPU sample
  with what `Collector.collect` receives. Read it with
  `iter_thread_frames(stack_frames)`, which yields `(thread_id, frames)` per
  sampled thread (OS thread id, frames innermost first), and
  `frame_location(frame)`, which returns `(funcname, filename, lineno)`
  (`lineno` is 0 for a frame without a location); these two functions are
  the supported view of a sample. `timestamp_ns` is
  `time.perf_counter_ns()` when the unwind started.

`GeckoContribution` (see `gecko.py`): `add_track(name, process_name)` returns
a `GeckoTrack` with `add_marker(name, start_ms, end_ms, data)`;
`add_thread_marker(tid, name, start_ms, end_ms, data)` places a marker on a
sampled CPU thread; `add_graph(name, series, process_name, schema_name)`
returns a `GeckoGraph` of `GeckoSeries` with `add_point(start_ms, end_ms,
values)`; `marker_schemas` holds Firefox marker schema dicts. The profiler
accepts only the field formats in `GECKO_FIELD_FORMATS` and the graph colours
in `GECKO_GRAPH_COLORS`; the collector replaces anything else so the profile
still loads.

Event payload schemas are plugin-owned. The framework reads only `metadata`
(for the `clock` pair) and writes only `health`, whose reserved keys are
`helper` (`failed`, `exited`, `overflow`, `warning`, `finished`, `error`),
`returncode`, `stderr_tail`, `command`, `notes`.

---

## Collector API

Every `Collector` has `collect_plugin_event(plugin_id, event_type, payload)`,
a no-op by default, plus two class flags:
`accepts_plugin_events` (the collector stores or renders events; otherwise the
sampler buffers them in `plugin_records`, a `PluginRecordBuffer` the CLI
summarises after the CPU output) and `accepts_sample_timestamp` (`collect`
takes `timestamp_us`, the sampler's unwind-start time).

---

## Live UI

- `g` toggles the plugin panel, `n` cycles plugins, `m` cycles the current
  plugin's panels. Every key also reaches every panel's `handle_key` after
  the TUI, so `x` and `r` apply to all of them and a panel can add keys of
  its own, shown in the footer as `'key':label` and listed under
  "Plugin keys (plugin_id)" in the help screen, right after the
  `g`/`n`/`m` lines. The footer shows `g`/`n`/`m` only while a plugin is
  loaded. Keys the filter prompt and the help screen consume are not
  forwarded to panels. The help screen clips at the bottom on a short
  terminal, never at the top.
- The plugin area is `PLUGIN_PANEL_HEIGHT` (12) lines or a third of the
  terminal, whichever is more, shrunk on short terminals so the header,
  three CPU rows and the footer stay on screen (never below a title and two
  plugin lines): a title line plus plugin lines. Before each render the TUI
  sets `panel.max_lines` to the number of plugin lines it will draw, so a
  panel can size its tables; lines beyond that are not drawn.

---

## Command line

- Unknown plugin ids are rejected at argument parsing.
- Plugins named with `--plugin` contribute their own options to `run` and
  `attach`; `--help` with `--plugin <id>` shows them.
- Plugins work with every output format: live panel, binary sidecar, Firefox
  Profiler tracks, or a text summary after the CPU output.

Naming a dotted module with `--plugin`, or installing a plugin package,
imports and runs its code, like `python -m`; only use plugins from sources
you trust.

---

## Adding a plugin

1. Create a module, anywhere importable, with a `SamplingPlugin` subclass
   exposed as `PLUGIN`.
2. Implement a `PluginPanel` subclass for the TUI if the plugin has a live
   view, `summarize` for text output and `gecko_contribution` for the Firefox
   Profiler.
3. Enable it: `--plugin my_package.my_module`, or `--plugin my_plugin`
   once the package registers that id as an entry point.

A plugin distributed as a package registers its id as an entry point so that
`replay` and the Python helper process, which only know the id from the
event records, find it too:

```toml
[project.entry-points."profiling.sampling.plugins"]
my_plugin = "my_package.my_module:PLUGIN"
```

Tests, in `Lib/test/test_profiling/test_sampling_profiler/`:
`test_plugins.py` covers the registry, the helper process, the buffer and
summary, the sidecar, the sampler integration, the panel base class, the
gecko export and the CLI; `test_live_collector_plugins.py` covers the plugin
panel and widget in the live collector and, like the other live collector
tests, runs only where curses is available (`-u curses`). Both use the
plugins defined in `_plugin_helpers.py`.

---

## Status register

| Item | State | Owner |
|---|---|---|
| Helper lifecycle, reader thread, exit reporting | built | profiler |
| Dotted-module plugin resolution | built | profiler |
| Entry point plugin resolution (`profiling.sampling.plugins` group) | built | profiler |
| Target environment injection for `run` | built | profiler |
| Per-sample `observe_sample` hook | built | profiler |
| Plugin-specific CLI options (`register_cli_options`, `extract_cli_config`) | built | profiler |
| Sidecar format | built: JSON lines with a magic header, readable without the profiler | profiler |
| Replay of plugin events into non-live collectors | built: text summary via `summarize` | profiler |
| Non-live capture in formats other than binary | built: events buffered and summarised after the CPU output | profiler |
| Plugin data in the Firefox Profiler (gecko) export | built: tracks, thread markers and graphs through `gecko_contribution`, for live capture and `replay --gecko` | profiler |
| Framework unit tests | built: `test_plugins.py` and `test_live_collector_plugins.py`, no hardware needed | profiler |
| Live panel key dispatch (`handle_key`, `key_bindings`, help listing) | built | profiler |
| Reference documentation (`Doc/library/profiling.sampling.rst`, "Profiler plugins" section) | built | profiler |
| `Misc/NEWS.d` entry | blocked: needs the issue number of the upstream submission | profiler |
| Upstream submission split: framework and tests, Firefox Profiler export, live panel additions | optional: the files already separate that way | profiler |
| `accepts_sample_timestamp` checked with `is True` in the sampler | open: the existing tests use `Mock` collectors, whose attributes are truthy; a `spec` on those mocks would allow a plain truth test | profiler |
