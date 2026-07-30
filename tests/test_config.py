from adguard_sync.config import Config, SyncState


def test_config_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv("ADGUARD_SYNC_CONFIG_DIR", str(tmp_path))
    config = Config.load()
    assert config.settings_dir is None
    assert config.drive_folder == "AdGuard Sync"
    assert config.keep_versions == 10
    assert config.resolved_credentials_file() == tmp_path / "credentials.json"


def test_config_save_load_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("ADGUARD_SYNC_CONFIG_DIR", str(tmp_path))
    config = Config.load()
    config.settings_dir = "/some/where"
    config.keep_versions = 5
    config.save()

    loaded = Config.load()
    assert loaded.settings_dir == "/some/where"
    assert loaded.keep_versions == 5


def test_config_ignores_unknown_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("ADGUARD_SYNC_CONFIG_DIR", str(tmp_path))
    (tmp_path / "config.json").write_text(
        '{"keep_versions": 3, "future_option": true}', encoding="utf-8"
    )
    config = Config.load()
    assert config.keep_versions == 3


def test_state_round_trip(tmp_path):
    path = tmp_path / "state.json"
    assert SyncState.load(path) == SyncState()

    state = SyncState(
        last_backup_name="adguard-macos-20260730-123456.zip",
        last_local_mtime=123.0,
        last_remote_time=456.0,
    )
    state.save(path)
    assert SyncState.load(path) == state
