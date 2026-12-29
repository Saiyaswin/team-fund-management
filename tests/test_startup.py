import subprocess
import sys

import pytest

from tools import local_profile


def test_factory_import_does_not_validate_ambient_settings():
    subprocess.run([sys.executable, "-E", "-s", "-c", """
import os, sys
os.environ.update(DB_ENABLED='true', DB_PASSWORD='', APP_ENV='development',
                  DB_HOST='127.0.0.1', DB_PORT='3307', SYNTHETIC_DATA_ONLY='true')
from app.factory import create_app
assert 'app.main' not in sys.modules
from pydantic import ValidationError
try:
    import app.main
except ValidationError as error:
    assert 'Database credentials missing' in str(error)
else:
    raise AssertionError('Default entry point skipped validation')
"""], check=True)


def test_launcher_rejects_ambient_database_override(monkeypatch):
    monkeypatch.setattr(local_profile, 'local_workstation', lambda: True)
    monkeypatch.setenv('APP_ENV', 'development')
    monkeypatch.setenv('DB_ENABLED', 'true')
    with pytest.raises(ValueError, match='Conflicting database'):
        local_profile.serve()
