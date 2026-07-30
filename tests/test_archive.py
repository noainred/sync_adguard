import zipfile

import pytest

from adguard_sync.archive import (
    create_backup_zip,
    dir_latest_mtime,
    extract_backup_zip,
)


def make_settings_dir(tmp_path):
    settings = tmp_path / "settings"
    (settings / "sub").mkdir(parents=True)
    (settings / "config.json").write_text('{"a": 1}', encoding="utf-8")
    (settings / "sub" / "rules.txt").write_text("||example.com^", encoding="utf-8")
    (settings / "debug.log").write_text("log", encoding="utf-8")
    return settings


def test_backup_and_restore_round_trip(tmp_path):
    settings = make_settings_dir(tmp_path)
    zip_path = tmp_path / "backup.zip"

    added, skipped = create_backup_zip(settings, zip_path, exclude=["*.log"])
    assert added == 2
    assert skipped == []

    restore_dir = tmp_path / "restored"
    count = extract_backup_zip(zip_path, restore_dir)
    assert count == 2
    assert (restore_dir / "config.json").read_text(encoding="utf-8") == '{"a": 1}'
    assert (restore_dir / "sub" / "rules.txt").read_text(encoding="utf-8") == "||example.com^"
    assert not (restore_dir / "debug.log").exists()


def test_backup_missing_dir_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        create_backup_zip(tmp_path / "nope", tmp_path / "backup.zip")


def test_extract_rejects_path_traversal(tmp_path):
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("../outside.txt", "boom")

    with pytest.raises(ValueError):
        extract_backup_zip(evil, tmp_path / "target")
    assert not (tmp_path / "outside.txt").exists()


def test_dir_latest_mtime(tmp_path):
    assert dir_latest_mtime(tmp_path / "nope") is None

    empty = tmp_path / "empty"
    empty.mkdir()
    assert dir_latest_mtime(empty) is None

    settings = make_settings_dir(tmp_path)
    latest = dir_latest_mtime(settings)
    expected = max(
        p.stat().st_mtime for p in settings.rglob("*") if p.is_file()
    )
    assert latest == expected
