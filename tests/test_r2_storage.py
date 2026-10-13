from pathlib import Path
from unittest import mock

from botocore.exceptions import ClientError

from bot.storage.r2 import (
    R2_CONNECT_TIMEOUT_SECONDS,
    R2_READ_TIMEOUT_SECONDS,
    R2_RETRY_MODE,
    R2_TOTAL_ATTEMPTS,
    R2Storage,
)


def _client_error(code: str, operation: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": code}}, operation)


def _storage(monkeypatch, *, prefix="", client=None):
    client = client or mock.Mock()
    client.head_bucket.return_value = {}
    session = mock.Mock()
    session.client.return_value = client
    monkeypatch.setattr("boto3.session.Session", mock.Mock(return_value=session))
    storage = R2Storage(
        account_id="account",
        bucket="bucket",
        access_key_id="access",
        secret_access_key="secret",
        prefix=prefix,
    )
    return storage, client


def test_r2_client_uses_explicit_bounded_network_policy(monkeypatch):
    client = mock.Mock()
    client.head_bucket.return_value = {}
    session = mock.Mock()
    session.client.return_value = client
    monkeypatch.setattr("boto3.session.Session", mock.Mock(return_value=session))

    R2Storage(
        account_id="account",
        bucket="bucket",
        access_key_id="access",
        secret_access_key="secret",
    )

    config = session.client.call_args.kwargs["config"]
    assert config.connect_timeout == R2_CONNECT_TIMEOUT_SECONDS == 3
    assert config.read_timeout == R2_READ_TIMEOUT_SECONDS == 10
    assert config.retries == {
        "mode": R2_RETRY_MODE,
        "total_max_attempts": R2_TOTAL_ATTEMPTS,
    } == {"mode": "standard", "total_max_attempts": 3}


def test_r2_uses_deployed_keys_without_implicit_prefix(monkeypatch, tmp_path):
    storage, client = _storage(monkeypatch)
    source = tmp_path / "database.json"
    source.write_text("{}", encoding="utf-8")

    assert storage.object_key("data/database.json") == "data/database.json"
    assert storage.object_key("logs/audit.log") == "logs/audit.log"
    assert storage.upload_file(source, "data/database.json") is True
    client.upload_file.assert_called_once_with(
        str(source), "bucket", "data/database.json"
    )


def test_r2_prefix_is_applied_once(monkeypatch):
    storage, _ = _storage(monkeypatch, prefix="campaign")

    assert storage.object_key("data/database.json") == "campaign/data/database.json"
    assert storage.object_key("campaign/data/database.json") == "campaign/data/database.json"


def test_r2_missing_object_preserves_local_restore_target(monkeypatch, tmp_path):
    client = mock.Mock()
    client.head_bucket.return_value = {}
    client.download_file.side_effect = _client_error("NoSuchKey", "GetObject")
    storage, _ = _storage(monkeypatch, client=client)
    destination = tmp_path / "database.json"
    destination.write_text('{"local": true}', encoding="utf-8")

    assert storage.download_to_file("data/database.json", destination) is False
    assert destination.read_text(encoding="utf-8") == '{"local": true}'
    assert [call.args[1] for call in client.download_file.call_args_list] == [
        "data/database.json",
        "/data/database.json",
    ]


def test_r2_forbidden_restore_preserves_local_target(monkeypatch, tmp_path):
    client = mock.Mock()
    client.head_bucket.return_value = {}
    client.download_file.side_effect = _client_error("AccessDenied", "GetObject")
    storage, _ = _storage(monkeypatch, client=client)
    destination = tmp_path / "database.json"
    destination.write_text('{"local": true}', encoding="utf-8")

    assert storage.download_to_file("data/database.json", destination) is False
    assert destination.read_text(encoding="utf-8") == '{"local": true}'
    assert client.download_file.call_count == 1


def test_r2_restore_falls_back_to_legacy_leading_slash_key(monkeypatch, tmp_path):
    client = mock.Mock()
    client.head_bucket.return_value = {}

    def download(_bucket, key, target):
        if key == "data/database.json":
            raise _client_error("NoSuchKey", "GetObject")
        Path(target).write_text('{"legacy": true}', encoding="utf-8")

    client.download_file.side_effect = download
    storage, _ = _storage(monkeypatch, client=client)
    destination = tmp_path / "database.json"

    assert storage.download_to_file("data/database.json", destination) is True
    assert destination.read_text(encoding="utf-8") == '{"legacy": true}'
    assert [call.args[1] for call in client.download_file.call_args_list] == [
        "data/database.json",
        "/data/database.json",
    ]


def test_r2_prefixed_restore_falls_back_to_legacy_leading_slash_key(
    monkeypatch, tmp_path
):
    client = mock.Mock()
    client.head_bucket.return_value = {}

    def download(_bucket, key, target):
        if key == "campaign/data/database.json":
            raise _client_error("NoSuchKey", "GetObject")
        Path(target).write_text('{"legacy": true}', encoding="utf-8")

    client.download_file.side_effect = download
    storage, _ = _storage(monkeypatch, prefix="campaign", client=client)
    destination = tmp_path / "database.json"

    assert storage.download_to_file("data/database.json", destination) is True
    assert [call.args[1] for call in client.download_file.call_args_list] == [
        "campaign/data/database.json",
        "/campaign/data/database.json",
    ]


def test_r2_forbidden_upload_falls_back_to_local_file(monkeypatch, tmp_path):
    client = mock.Mock()
    client.head_bucket.return_value = {}
    client.upload_file.side_effect = _client_error("AccessDenied", "PutObject")
    storage, _ = _storage(monkeypatch, client=client)
    source = tmp_path / "database.json"
    source.write_text('{"committed": true}', encoding="utf-8")

    assert storage.upload_file(source, "data/database.json") is False
    assert source.read_text(encoding="utf-8") == '{"committed": true}'


def test_r2_download_does_not_follow_preexisting_fixed_temporary_symlink(monkeypatch, tmp_path):
    storage, client = _storage(monkeypatch)
    destination = tmp_path / "database.json"
    victim = tmp_path / "protected.json"
    victim.write_bytes(b"protected")
    fixed_temporary = destination.with_suffix(".json.tmp")
    fixed_temporary.symlink_to(victim)

    def download(_bucket, _key, target):
        Path(target).write_bytes(b'{"remote": true}')

    client.download_file.side_effect = download
    assert storage.download_to_file("data/database.json", destination)
    assert victim.read_bytes() == b"protected"
    assert fixed_temporary.is_symlink()
    assert destination.read_bytes() == b'{"remote": true}'
    assert not list(tmp_path.glob(".r2-download-*"))
