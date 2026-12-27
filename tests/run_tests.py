"""Alle PC-Tests ausführen (kein Gerät nötig) - in BEIDEN Betriebsarten
(edition.py: online und hmi), je in einem eigenen Python-Prozess, weil die
Betriebsart beim Import festgelegt wird:

    python3 tests/run_tests.py          # beide Betriebsarten
    python3 tests/run_tests.py -v       # ausführlich
    TAB5_MODE=hmi python3 tests/run_tests.py   # nur eine Betriebsart

Testdateien, die nur zu einer Betriebsart gehören, rufen
_helpers.require_mode("online"/"hmi") auf und gelten sonst als übersprungen.
Benötigt nur Python 3 (requests ist optional, node optional für den JS-Syntaxtest).
"""

import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))

if __name__ == "__main__":
    if os.environ.get("TAB5_MODE") not in ("online", "hmi"):
        ok = True
        for mode in ("online", "hmi"):
            print("=" * 70)
            print("Betriebsart %s" % mode)
            print("=" * 70, flush=True)
            env = dict(os.environ, TAB5_MODE=mode)
            ok = subprocess.call([sys.executable, os.path.abspath(__file__)] + sys.argv[1:], env=env) == 0 and ok
        print("BEIDE Betriebsarten OK" if ok else "FEHLER in mindestens einer Betriebsart")
        sys.exit(0 if ok else 1)
    sys.path.insert(0, HERE)
    import _helpers  # noqa: E402,F401  (Pfade + Ersatzmodule)
    verbosity = 2 if "-v" in sys.argv else 1
    suite = unittest.defaultTestLoader.discover(HERE, pattern="test_*.py", top_level_dir=HERE)
    result = unittest.TextTestRunner(verbosity=verbosity).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
