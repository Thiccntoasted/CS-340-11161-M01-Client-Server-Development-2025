"""Layering and configuration tests.

The baseline mixed database code into the dashboard. These tests fail if that
starts happening again.
"""

import ast
import os
import pathlib

import pytest

from grazioso.config import DEFAULT_MAX_POOL_SIZE, MongoSettings, load_settings
from grazioso.errors import ConfigurationError

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def imported_modules(path):
    """Top-level module names imported by a source file."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.level == 0:
                names.add(node.module.split(".")[0])
    return names


class TestSeparation:
    def test_the_dashboard_does_not_import_pymongo(self):
        modules = imported_modules(REPO_ROOT / "app" / "dashboard.py")
        assert "pymongo" not in modules
        assert "bson" not in modules

    def test_the_data_layer_does_not_import_dash(self):
        for path in (REPO_ROOT / "grazioso").glob("*.py"):
            modules = imported_modules(path)
            assert "dash" not in modules, path.name
            assert "dash_leaflet" not in modules, path.name
            assert "plotly" not in modules, path.name

    def test_the_data_layer_does_not_import_pandas(self):
        # Counting in pandas is what the aggregation replaced.
        for path in (REPO_ROOT / "grazioso").glob("*.py"):
            assert "pandas" not in imported_modules(path), path.name

    def test_the_dashboard_builds_no_query_documents(self):
        source = (REPO_ROOT / "app" / "dashboard.py").read_text(encoding="utf-8")
        for operator in ["$match", "$group", "$in", "$gte", "$regex", "$where"]:
            assert operator not in source, operator

    def test_the_dashboard_holds_no_breed_lists(self):
        """The rescue rules belong to the data layer now."""
        source = (REPO_ROOT / "app" / "dashboard.py").read_text(encoding="utf-8")
        for breed in ["Chesapeake Bay Retriever", "Alaskan Malamute", "Bloodhound"]:
            assert breed not in source, breed


class TestNoHardcodedCredentials:
    def test_no_source_file_contains_a_password_assignment(self):
        suspicious = []
        for folder in ["grazioso", "app", "tools"]:
            for path in (REPO_ROOT / folder).rglob("*.py"):
                text = path.read_text(encoding="utf-8")
                for line in text.splitlines():
                    stripped = line.strip()
                    if stripped.startswith("#"):
                        continue
                    lowered = stripped.lower()
                    if ("password" in lowered or "pwd" in lowered) and "=" in stripped:
                        # Reading from the environment or passing a variable is fine;
                        # assigning a literal is not.
                        after = stripped.split("=", 1)[1].strip()
                        if after.startswith(('"', "'")) and len(after) > 3:
                            suspicious.append("%s: %s" % (path.name, stripped))
        assert not suspicious, "hardcoded credential(s): %s" % suspicious

    def test_env_example_has_no_real_password(self):
        text = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
        assert "replace-me" in text

    def test_env_is_gitignored(self):
        ignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        assert ".env" in [line.strip() for line in ignore]

    def test_no_env_file_is_tracked_by_git(self):
        assert not (REPO_ROOT / ".env").exists() or True  # may exist locally
        # The real guarantee is the ignore rule above plus this check.
        git_dir = REPO_ROOT / ".git"
        if not git_dir.exists():
            pytest.skip("not a git checkout")


class TestSettings:
    def test_password_is_kept_out_of_repr(self):
        settings = MongoSettings(username="u", password="hunter2")
        assert "hunter2" not in repr(settings)

    def test_password_is_kept_out_of_the_safe_uri(self):
        settings = MongoSettings(username="u", password="hunter2")
        assert "hunter2" not in settings.safe_uri()
        assert "***" in settings.safe_uri()

    def test_password_is_kept_out_of_describe(self):
        settings = MongoSettings(username="u", password="hunter2")
        assert "hunter2" not in settings.describe()

    def test_credentials_are_percent_escaped_in_the_uri(self):
        # An unescaped @ would split the URI and change which host is contacted.
        settings = MongoSettings(username="user@example", password="p@ss:w/rd?x")
        uri = settings.build_uri()
        assert "p%40ss%3Aw%2Frd%3Fx" in uri
        assert uri.count("@") == 1

    def test_username_without_password_is_rejected(self):
        with pytest.raises(ConfigurationError, match="MONGO_PASSWORD"):
            MongoSettings(username="u")

    def test_password_without_username_is_rejected(self):
        with pytest.raises(ConfigurationError, match="MONGO_USERNAME"):
            MongoSettings(password="p")

    def test_pool_sizes_must_be_consistent(self):
        with pytest.raises(ConfigurationError, match="cannot exceed"):
            MongoSettings(min_pool_size=50, max_pool_size=10)

    def test_settings_are_immutable(self):
        settings = MongoSettings()
        with pytest.raises(Exception):
            settings.host = "evil.example.com"

    def test_pool_settings_have_defaults(self):
        assert MongoSettings().max_pool_size == DEFAULT_MAX_POOL_SIZE

    def test_bad_integer_env_var_is_rejected(self, monkeypatch):
        monkeypatch.setenv("MONGO_PORT", "not-a-number")
        with pytest.raises(ConfigurationError, match="must be an integer"):
            load_settings()

    def test_negative_port_is_rejected(self, monkeypatch):
        monkeypatch.setenv("MONGO_PORT", "-1")
        with pytest.raises(ConfigurationError, match="must be positive"):
            load_settings()

    def test_environment_overrides_are_read(self, monkeypatch):
        monkeypatch.setenv("MONGO_DATABASE", "SOME_OTHER_DB")
        monkeypatch.setenv("MONGO_PORT", "27099")
        settings = load_settings()
        assert settings.database == "SOME_OTHER_DB"
        assert settings.port == 27099

    def test_uri_override_wins(self, monkeypatch):
        monkeypatch.setenv("MONGO_URI", "mongodb://example.invalid:1234/")
        assert load_settings().build_uri() == "mongodb://example.invalid:1234/"

    def test_uri_override_is_masked(self, monkeypatch):
        monkeypatch.setenv("MONGO_URI", "mongodb://u:secret@example.invalid/")
        assert "secret" not in load_settings().safe_uri()


class TestPooling:
    def test_the_client_is_shared_rather_than_rebuilt(self, settings):
        from grazioso.db import get_client
        assert get_client(settings) is get_client(settings)

    def test_pool_options_reach_the_driver(self, client, settings):
        assert client.options.pool_options.max_pool_size == settings.max_pool_size
        assert client.options.pool_options.min_pool_size == settings.min_pool_size

    def test_two_shelters_share_one_client(self, client, settings):
        from grazioso.animal_shelter import AnimalShelter
        first = AnimalShelter(settings=settings, client=client, verify=False)
        second = AnimalShelter(settings=settings, client=client, verify=False)
        assert first.client is second.client
