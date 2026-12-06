"""
Test isolation: point the app at a throwaway data directory *before* anything imports ``app``.

Without this, importing ``app.main`` would open (and migrate) the real ``./data/webable_app.db``.
"""

import os
import tempfile

_TEST_DATA_DIR = tempfile.mkdtemp(prefix="webable-tests-")
os.environ["WEBABLE_DATA_DIR"] = _TEST_DATA_DIR
