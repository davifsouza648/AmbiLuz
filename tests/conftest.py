"""Os testes nunca tocam na configuração de verdade: cada um usa uma pasta temporária."""
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["AMBILUZ_DATA"] = tempfile.mkdtemp(prefix="ambiluz-testes-")

from ambiluz import config  # noqa: E402


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    for name, file in (("CONFIG_PATH", "config.json"), ("DEVICES_PATH", "devices.json"),
                       ("CLOUD_PATH", "tinytuya.json"), ("SESSION_PATH", "tuya_session.json")):
        monkeypatch.setattr(config, name, tmp_path / file)
    return tmp_path
