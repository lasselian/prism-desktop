"""Classic is chosen before the first import of ui, so tests/ui/test_classic.py runs this folder in its own process."""

import ui

collect_ignore_glob = [] if ui.CLASSIC else ['test_*.py']
