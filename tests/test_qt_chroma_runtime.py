"""Exercise native Qt and Chroma in both the test process and a fresh interpreter."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from modules import chroma_runtime
from services.gui_api.memory_service import MemoryGuiService


def test_qt_then_vector_write_in_clean_process(tmp_path):
    # A fresh process is important: a previously imported native module can mask
    # the Windows DLL ordering issue. Never write to the desktop's real index.
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", SUZU_DATA_DIR=str(tmp_path),
               ANONYMIZED_TELEMETRY="false", PYTHONUTF8="1")
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(root), env.get("PYTHONPATH"))))
    script = """
import sys
from concurrent.futures import ThreadPoolExecutor

import modules.gui
from PySide6.QtWidgets import QApplication, QPlainTextEdit

app = QApplication([])
editor = QPlainTextEdit()
editor.show()
app.processEvents()
assert 'chromadb' not in sys.modules

from modules.chroma_runtime import open_chroma_client

def index():
    client = open_chroma_client('scratch')
    collection = client.get_or_create_collection('qt_then_vectors')
    collection.upsert(ids=['note'], embeddings=[[1., 0.]], documents=['hello'])
    assert collection.query(query_embeddings=[[1., 0.]], n_results=1)['ids'] == [['note']]

with ThreadPoolExecutor(1) as pool:
    pool.submit(index).result(timeout=60)
editor.close()
app.processEvents()
"""
    result = subprocess.run(
        [sys.executable, "-B", "-X", "faulthandler", "-c", script],
        cwd=tmp_path, env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=90,
    )
    assert result.returncode == 0, (result.returncode, result.stdout, result.stderr)


@pytest.mark.parametrize("runtime", [None, ("shiboken6/MSVCP140.dll", (14, 29))])
def test_unsafe_runtime_does_not_open_index_or_break_gui(tmp_path, monkeypatch, runtime):
    monkeypatch.setattr(chroma_runtime, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(chroma_runtime, "prepare_windows_runtime", lambda: runtime)
    folder = tmp_path / "chroma"
    with pytest.raises(RuntimeError, match="MSVCP140"):
        chroma_runtime.open_chroma_client(str(folder))
    assert not folder.exists()
    import config
    monkeypatch.setattr(config, "MEMORY_DB_PATH", str(folder))
    service = MemoryGuiService(brain=SimpleNamespace(embedding_service=object()))
    result = service.list_legacy_vectors()
    assert result["ok"] is False and "MSVCP140" in result["error"]
    assert not folder.exists()
