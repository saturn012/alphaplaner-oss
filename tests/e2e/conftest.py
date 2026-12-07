import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

if os.environ.get('ALPHAPLANER_E2E') != '1':
    collect_ignore_glob = ['test_*.py']


@pytest.fixture(autouse=True)
def tokens():
    """Override the unit-test token fixture: the demo server sets its own tokens."""
    return {}
