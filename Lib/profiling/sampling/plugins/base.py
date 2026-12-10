"""Plugin base class.

A plugin adds an external data source to the sampling profiler:
a helper process that emits events while the target runs, and renderers
that turn those events into a live TUI panel, a text summary, or Firefox
Profiler tracks. A plugin module exposes its plugin as a ``SamplingPlugin``
subclass named ``PLUGIN``::

    class MyPlugin(SamplingPlugin):
        plugin_id = "my_plugin"

        @classmethod
        def default_config(cls):
            return {"interval_ms": 250}

        def helper_command(self):
            return ["my-helper", "--pid", str(self.config["target_pid"])]

        def create_panel(self):
            return MyPanel()

    PLUGIN = MyPlugin

Every method has a default, so a plugin implements only what it provides.
Configuration is resolved at class level (``default_config`` merged with
command line options from ``extract_cli_config`` and any caller overrides)
because the command line parser needs ``register_cli_options`` before any
instance exists; the profiler then instantiates the class with the resolved
config, adding ``target_pid`` once the profiled process is known.
"""

class SamplingPlugin:
    """Base class for plugins; subclasses set ``plugin_id``."""

    plugin_id = ""

    def __init__(self, config=None):
        self.config = dict(config or {})

    # ---- configuration ----------------------------------------------------

    @classmethod
    def default_config(cls):
        """Default helper and panel configuration."""
        return {}

    @classmethod
    def register_cli_options(cls, parser):
        """Add the plugin's options to a ``run``/``attach`` argument parser.

        Called only when the plugin is named with ``--plugin`` on the command
        line, so the options exist exactly when the plugin is enabled.
        """

    @classmethod
    def extract_cli_config(cls, args):
        """Config overrides taken from parsed command line options."""
        return {}

    # ---- helper process -----------------------------------------------------

    def helper_command(self):
        """Argv of a native helper speaking the JSON-lines event protocol.

        Return ``None`` to run ``run_helper`` in a Python helper process
        instead.
        """
        return None

    def run_helper(self, emit):
        """In-Python helper body; call ``emit(event_type, payload)`` per event.

        Runs in a helper process started with this plugin's config, so
        ``self.config["target_pid"]`` is set. Return when finished. The
        default reports that the plugin has no helper.
        """
        emit("health", {"helper": "error", "notes": ["plugin provides no helper"]})

    def target_environment(self):
        """Environment variables to set on a target started by ``run``."""
        return {}

    # ---- outputs ------------------------------------------------------------

    def create_panel(self):
        """A ``PluginPanel`` for the live TUI, or ``None``."""
        return None

    def summarize(self, records):
        """Text lines summarising ``records`` (``PluginRecord``), or ``None``.

        Used for output formats without a live panel or sidecar and for
        ``replay`` into them. ``None`` selects a generic event count.
        """
        return None

    def gecko_contribution(self, records, clock):
        """A ``GeckoContribution`` for the Firefox Profiler export, or ``None``.

        ``clock`` is a ``PluginClock`` converting the plugin's wall-clock
        nanoseconds to profile milliseconds.
        """
        return None
