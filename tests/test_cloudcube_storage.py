import sys
from pathlib import Path
from unittest import mock

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from bot.storage.cloudcube import CloudCubeConfig, CloudCubeStorage


def test_from_url_without_credentials():
    config = CloudCubeConfig.from_url(
        "https://bucket-name.s3.amazonaws.com/cube-name/some/prefix"
    )

    assert config.bucket == "bucket-name"
    assert config.prefix == "cube-name/some/prefix"
    assert config.access_key is None
    assert config.secret_key is None
    assert config.region == "us-east-1"


def test_from_env_initialises_with_explicit_credentials(monkeypatch):
    monkeypatch.setenv(
        "CLOUDCUBE_URL",
        "https://cloud-cube.s3.amazonaws.com/bucket-name/some/prefix",
    )
    monkeypatch.setenv("CLOUDCUBE_ACCESS_KEY_ID", "access-key")
    monkeypatch.setenv("CLOUDCUBE_SECRET_ACCESS_KEY", "secret-key")

    mock_client = mock.Mock()
    mock_client.head_bucket.return_value = {}

    class DummySession:
        def __init__(self):
            self.kwargs = None

        def client(self, service_name, **kwargs):
            self.kwargs = kwargs
            return mock_client

    dummy_session = DummySession()

    with mock.patch("boto3.session.Session", return_value=dummy_session):
        storage = CloudCubeStorage.from_env()

    assert storage is not None
    mock_client.head_bucket.assert_called_once_with(Bucket="cloud-cube")
    assert dummy_session.kwargs["aws_access_key_id"] == "access-key"
    assert dummy_session.kwargs["aws_secret_access_key"] == "secret-key"


def test_region_query_parameter_sets_client_region(monkeypatch):
    monkeypatch.setenv(
        "CLOUDCUBE_URL",
        "https://cloud-cube.s3.amazonaws.com/bucket-name/some/prefix?region=eu-west-1",
    )
    monkeypatch.setenv("CLOUDCUBE_ACCESS_KEY_ID", "access-key")
    monkeypatch.setenv("CLOUDCUBE_SECRET_ACCESS_KEY", "secret-key")

    mock_client = mock.Mock()
    mock_client.head_bucket.return_value = {}

    class DummySession:
        def __init__(self):
            self.kwargs = None

        def client(self, service_name, **kwargs):
            self.kwargs = kwargs
            return mock_client

    dummy_session = DummySession()

    with mock.patch("boto3.session.Session", return_value=dummy_session):
        storage = CloudCubeStorage.from_env()

    assert storage is not None
    assert dummy_session.kwargs["region_name"] == "eu-west-1"


def test_from_url_with_virtual_hosted_style_prefix():
    config = CloudCubeConfig.from_url(
        "https://bucket-name.s3.amazonaws.com/virtual/hosted/prefix",
    )

    assert config.bucket == "bucket-name"
    assert config.prefix == "virtual/hosted/prefix"
    assert config.region == "us-east-1"


def test_from_env_virtual_hosted_style_sets_bucket_and_region(monkeypatch):
    monkeypatch.setenv(
        "CLOUDCUBE_URL",
        "https://virtual-bucket.s3.amazonaws.com/path/prefix?region=eu-west-1",
    )
    monkeypatch.setenv("CLOUDCUBE_ACCESS_KEY_ID", "access-key")
    monkeypatch.setenv("CLOUDCUBE_SECRET_ACCESS_KEY", "secret-key")

    mock_client = mock.Mock()
    mock_client.head_bucket.return_value = {}

    class DummySession:
        def __init__(self):
            self.kwargs = None

        def client(self, service_name, **kwargs):
            self.kwargs = kwargs
            return mock_client

    dummy_session = DummySession()

    with mock.patch("boto3.session.Session", return_value=dummy_session):
        storage = CloudCubeStorage.from_env()

    assert storage is not None
    assert storage.config.bucket == "virtual-bucket"
    assert storage.config.prefix == "path/prefix"
    assert dummy_session.kwargs["region_name"] == "eu-west-1"
    mock_client.head_bucket.assert_called_once_with(Bucket="virtual-bucket")


def test_parse_cloudcube_url_bucket_and_prefix():
    bucket, prefix = CloudCubeConfig._parse_cloudcube_url(
        "https://cloud-cube.s3.amazonaws.com/bucket-name/nested/prefix"
    )

    assert bucket == "cloud-cube"
    assert prefix == "bucket-name/nested/prefix"


def test_parse_cloudcube_url_cube_host_and_prefix():
    bucket, prefix = CloudCubeConfig._parse_cloudcube_url(
        "https://c12345.cloud-cube.net/cube-name/optional/prefix/"
    )

    assert bucket == "c12345"
    assert prefix == "cube-name/optional/prefix"


def test_parse_cloudcube_url_requires_path():
    with pytest.raises(ValueError):
        CloudCubeConfig._parse_cloudcube_url("https://cloud-cube.s3.amazonaws.com")
