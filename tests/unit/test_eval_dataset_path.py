from pathlib import Path

import pytest

from annexa.evals.runner import default_dataset


def test_env_dir_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "datasets" / "golden_use_cases.yaml"
    target.parent.mkdir()
    target.write_text("version: '1'\ncases: []\n")
    monkeypatch.setenv("ANNEXA_EVALS_DIR", str(tmp_path))
    assert default_dataset() == target


def test_working_directory_is_used_outside_the_source_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "evals" / "datasets" / "golden_use_cases.yaml"
    target.parent.mkdir(parents=True)
    target.write_text("version: '1'\ncases: []\n")
    monkeypatch.delenv("ANNEXA_EVALS_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    assert default_dataset() == target
