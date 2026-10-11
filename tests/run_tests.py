"""Alle PC-Tests ausführen (kein Gerät nötig):

    python3 tests/run_tests.py          # alle
    python3 tests/run_tests.py -v       # ausführlich

Benötigt nur Python 3 (requests ist optional, node optional für den JS-Syntaxtest).
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _helpers  # noqa: E402,F401  (Pfade + Ersatzmodule)

if __name__ == "__main__":
    verbosity = 2 if "-v" in sys.argv else 1
    suite = unittest.defaultTestLoader.discover(HERE, pattern="test_*.py", top_level_dir=HERE)
    result = unittest.TextTestRunner(verbosity=verbosity).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
