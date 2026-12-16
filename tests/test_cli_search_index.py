# SPDX-FileCopyrightText: Fondation RERO+
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Test cli search index commands."""

import json
import sys
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from invenio_search import current_search, current_search_client
from opensearchpy.exceptions import NotFoundError, OpenSearchException, RequestError

from rero_invenio_base.cli.search.index import (
    _watch_reindex_task,
    close_index,
    create_index,
    info,
    move_index,
    open_index,
    rebuild_index,
    reindex,
    switch_index,
    update_mapping,
)


def test_cli_search_reindex(app, search_runner):
    """Test reindex command."""
    runner = search_runner

    with patch("rero_invenio_base.cli.search.index.current_search_client") as mock_client:
        mock_client.reindex = MagicMock(return_value={"task": "task_123"})
        res = runner.invoke(reindex, ["source_index", "dest_index"], obj=app)
        assert res.exit_code == 0
        assert "task_123" in res.output


def test_cli_search_open_index(app, search_runner):
    """Test open index command."""
    runner = search_runner

    with patch("rero_invenio_base.cli.search.index.Index") as mock_index:
        mock_index.return_value.open.return_value = {"acknowledged": True}
        res = runner.invoke(open_index, [], obj=app)
        assert res.exit_code == 0


def test_cli_search_open_index_error(app, search_runner):
    """Test open index command with error."""
    runner = search_runner

    with patch("rero_invenio_base.cli.search.index.Index") as mock_index:
        mock_index.return_value.open.side_effect = OpenSearchException("Cannot open index")
        res = runner.invoke(open_index, ["-i", "test_index"], obj=app)
        assert res.exit_code == 1
        assert "Cannot open index" in res.output


def test_cli_search_close_index_requires_index(app, search_runner):
    """Close refuses to run without an explicit index, rather than close them all."""
    with patch("rero_invenio_base.cli.search.index.Index") as mock_index:
        res = search_runner.invoke(close_index, [], obj=app)
        assert res.exit_code == 2
        assert "Missing option '-i' / '--index'" in res.output
        mock_index.assert_not_called()


def test_cli_search_close_index_error(app, search_runner):
    """Test close index command with error."""
    runner = search_runner

    with patch("rero_invenio_base.cli.search.index.Index") as mock_index:
        mock_index.return_value.close.side_effect = OpenSearchException("Cannot close index")
        res = runner.invoke(close_index, ["-i", "test_index"], obj=app)
        assert res.exit_code == 1
        assert "Cannot close index" in res.output


def test_cli_search_info(app, search_runner):
    """Test info command."""
    runner = search_runner

    with patch("rero_invenio_base.cli.search.index.current_search_client") as mock_client:
        mock_client.indices.get = MagicMock(
            return_value={"test_index": {"aliases": {}, "mappings": {}, "settings": {}}}
        )
        res = runner.invoke(info, ["-i", "test"], obj=app)
        assert res.exit_code == 0


def test_cli_search_info_with_options(app, search_runner):
    """Test info command with display options."""
    runner = search_runner

    with patch("rero_invenio_base.cli.search.index.current_search_client") as mock_client:
        mock_client.indices.get = MagicMock(
            return_value={
                "test_index": {"aliases": {"test": {}}, "mappings": {"properties": {}}, "settings": {"index": {}}}
            }
        )
        res = runner.invoke(info, ["-i", "test", "-a", "-m", "-s"], obj=app)
        assert res.exit_code == 0


def _mock_fast_copy(mock_client, index="new-index", replicas="2"):
    """Answer the settings and health calls of the fast copy on a mocked client."""
    mock_client.indices.get_settings.return_value = {index: {"settings": {"index": {"number_of_replicas": replicas}}}}
    mock_client.cluster.health.return_value = {"number_of_data_nodes": 3, "status": "green", "timed_out": False}


def test_cli_search_move_index_error_create(app, search_runner):
    """Test move index exits 1 when the destination index cannot be created.

    ``new=MagicMock()`` is required: the Invenio proxies expose ``__await__``, so a
    bare ``patch()`` autodetects them as awaitable and installs an ``AsyncMock``
    whose children return coroutines instead of the configured values.
    """
    runner = search_runner

    with (
        patch("rero_invenio_base.cli.search.index.current_search_client", new=MagicMock()) as mock_client,
        patch("rero_invenio_base.cli.search.index.current_search", new=MagicMock()) as mock_search,
    ):
        mock_search.put_templates.return_value = []
        mock_search.aliases.get.return_value = {"test": "mapping.json"}
        mock_client.indices.create.side_effect = Exception("Create failed")

        with patch("builtins.open", create=True) as mock_open:
            mock_open.return_value.__enter__.return_value.read.return_value = "{}"
            res = runner.invoke(move_index, ["records", "old_index", "new_index", "-n", "0"], obj=app)
            assert res.exit_code == 1
            assert "ERROR CREATE: Create failed" in res.output


def test_cli_search_move_index_error_reindex(app, search_runner):
    """Test move index exits 2 when the reindex task reports failures."""
    runner = search_runner

    with (
        patch("rero_invenio_base.cli.search.index.current_search_client", new=MagicMock()) as mock_client,
        patch("rero_invenio_base.cli.search.index.current_search", new=MagicMock()) as mock_search,
        patch("builtins.open", create=True) as mock_open,
    ):
        mock_search.aliases.get.return_value = {"test": "mapping.json"}
        mock_open.return_value.__enter__.return_value.read.return_value = '{"mappings": {}}'
        mock_client.reindex.return_value = {"task": "task-1"}
        mock_client.tasks.get.return_value = {"completed": True, "response": {"failures": ["boom"]}}
        _mock_fast_copy(mock_client)

        res = runner.invoke(move_index, ["records", "old-index", "new-index", "--no-templates"], obj=app)

        assert res.exit_code == 2
        assert "ERROR REINDEX" in res.output
        # The create stage ran against the mocked client, never the real cluster.
        mock_client.indices.create.assert_called_once()
        assert not current_search_client.indices.exists(index="new-index")
        # A failed copy still puts the settings of the new index back, without waiting for its replicas.
        restored = mock_client.indices.put_settings.call_args_list[-1].kwargs["body"]["index"]
        assert restored == {"refresh_interval": None, "number_of_replicas": "2"}
        mock_client.cluster.health.assert_not_called()


def test_cli_search_move_index_error_switch(app, search_runner):
    """Test move index exits 3 when the alias switch fails."""
    runner = search_runner

    with (
        patch("rero_invenio_base.cli.search.index.current_search_client", new=MagicMock()) as mock_client,
        patch("rero_invenio_base.cli.search.index.current_search", new=MagicMock()) as mock_search,
        patch("builtins.open", create=True) as mock_open,
    ):
        mock_search.aliases.get.return_value = {"test": "mapping.json"}
        mock_open.return_value.__enter__.return_value.read.return_value = '{"mappings": {}}'
        mock_client.reindex.return_value = {"task": "task-1"}
        mock_client.tasks.get.return_value = {"completed": True, "response": {}}
        mock_client.indices.get_alias.side_effect = Exception("Switch failed")
        _mock_fast_copy(mock_client)

        res = runner.invoke(move_index, ["records", "old-index", "new-index", "--no-templates"], obj=app)

        assert res.exit_code == 3
        assert "ERROR SWITCH: Switch failed" in res.output
        assert not current_search_client.indices.exists(index="new-index")


@pytest.mark.parametrize(
    "options",
    [["--no-fast"], ["--interval", "0"]],
    ids=["no-fast", "not-waiting"],
)
def test_cli_search_move_index_keeps_settings(app, search_runner, options):
    """Without --fast, or without waiting for the copy, the settings of the new index are left alone."""
    with (
        patch("rero_invenio_base.cli.search.index.current_search_client", new=MagicMock()) as mock_client,
        patch("rero_invenio_base.cli.search.index.current_search", new=MagicMock()) as mock_search,
        patch("builtins.open", create=True) as mock_open,
    ):
        mock_search.aliases.get.return_value = {"test": "mapping.json"}
        mock_open.return_value.__enter__.return_value.read.return_value = '{"mappings": {}}'
        mock_client.reindex.return_value = {"task": "task-1"}
        mock_client.tasks.get.return_value = {"completed": True, "response": {}}

        res = search_runner.invoke(
            move_index, ["records", "old-index", "new-index", "--no-templates", *options], obj=app
        )

        assert res.exit_code == 0, res.output
        mock_client.indices.put_settings.assert_not_called()


def test_cli_search_move_index_fast_copy(app, search_runner, new_index_name1, new_index_name2):
    """The fast copy moves every document and puts the refresh and replica settings back."""
    current_search_client.indices.create(
        index=new_index_name1, body={"settings": {"number_of_shards": 1, "number_of_replicas": 0}}
    )
    for pid in range(3):
        current_search_client.index(index=new_index_name1, id=pid, body={"title": f"title {pid}"})
    current_search_client.indices.refresh(index=new_index_name1)
    current_search_client.indices.put_alias(index=new_index_name1, name="test-alias")

    res = search_runner.invoke(move_index, ["records", new_index_name1, new_index_name2, "--no-templates"], obj=app)

    assert res.exit_code == 0, res.output
    assert "refresh and replicas disabled during the copy" in res.output
    assert current_search_client.count(index=new_index_name2)["count"] == 3
    settings = current_search_client.indices.get_settings(index=new_index_name2)[new_index_name2]["settings"]["index"]
    assert settings.get("refresh_interval") != "-1"
    assert settings["number_of_replicas"] == "1"
    assert list(current_search_client.indices.get_alias(name="test-alias")) == [new_index_name2]


def test_cli_search_move_index_replicas_not_ready(app, search_runner, monkeypatch, new_index_name1, new_index_name2):
    """Replicas still missing when the wait is over are reported, and the alias moves to the complete index."""
    current_search_client.indices.create(index=new_index_name1, body={})
    current_search_client.indices.put_alias(index=new_index_name1, name="test-alias")
    health = current_search_client.cluster.health

    def short_wait_for_green(**kwargs):
        # the replica has no second node to go to: the server answers 408
        if "wait_for_status" in kwargs:
            kwargs |= {"wait_for_status": "green", "params": {"timeout": "1ms"}}
        return health(**kwargs)

    monkeypatch.setattr(current_search_client.cluster, "health", short_wait_for_green)
    res = search_runner.invoke(move_index, ["records", new_index_name1, new_index_name2, "--no-templates"], obj=app)
    assert res.exit_code == 0, res.output
    assert "still yellow after 1h" in res.output
    assert list(current_search_client.indices.get_alias(name="test-alias")) == [new_index_name2]


def test_cli_search_move_index_not_waiting(app, search_runner, new_index_name1, new_index_name2):
    """--interval 0 does not wait for the copy, so the alias must stay on the complete index."""
    current_search_client.indices.create(index=new_index_name1, body={})
    current_search_client.indices.put_alias(index=new_index_name1, name="test-alias")
    res = search_runner.invoke(
        move_index, ["records", new_index_name1, new_index_name2, "--no-templates", "--interval", "0"], obj=app
    )
    assert res.exit_code == 0, res.output
    assert f"index switch {new_index_name1} {new_index_name2}" in res.output
    assert list(current_search_client.indices.get_alias(name="test-alias")) == [new_index_name1]


# Integration tests using real OpenSearch instance


def test_cli_search_create_index_error(app, search_runner, new_index_name1):
    """Creating an index twice reports the error instead of raising."""
    res = search_runner.invoke(create_index, ["records", new_index_name1], obj=app)
    assert res.exit_code == 0
    assert f"Index {new_index_name1} created." in res.output

    res = search_runner.invoke(create_index, ["records", new_index_name1], obj=app)
    assert res.exit_code == 1
    assert "ERROR CREATE" in res.output


def test_cli_search_info_real_index(app, search_runner, new_index_name1):
    """Test info command with real OpenSearch index."""
    runner = search_runner

    # Create a real index
    current_search_client.indices.create(
        index=new_index_name1,
        body={"settings": {"number_of_shards": 1}, "mappings": {"properties": {"title": {"type": "text"}}}},
    )

    # Test info command
    res = runner.invoke(info, ["-i", new_index_name1], obj=app)
    assert res.exit_code == 0
    assert new_index_name1 in res.output

    # Test with all options
    res = runner.invoke(info, ["-i", new_index_name1, "-a", "-m", "-s"], obj=app)
    assert res.exit_code == 0
    assert "aliases" in res.output
    assert "mappings" in res.output or "properties" in res.output
    assert "settings" in res.output


def test_cli_search_open_close_real_index(app, search_runner, new_index_name1):
    """Test open and close commands with real OpenSearch index."""
    runner = search_runner

    # Create a real index
    current_search_client.indices.create(
        index=new_index_name1,
        body={"settings": {"number_of_shards": 1}},
    )

    # Close the index
    res = runner.invoke(close_index, ["-i", new_index_name1], obj=app)
    assert res.exit_code == 0

    # Verify it's closed by checking index status
    status = current_search_client.indices.get(new_index_name1)
    assert status[new_index_name1]["settings"]["index"]["verified_before_close"] == "true"

    # Open the index
    res = runner.invoke(open_index, ["-i", new_index_name1], obj=app)
    assert res.exit_code == 0


def test_cli_search_switch_index_real(app, search_runner, new_index_name1, new_index_name2):
    """Test switch command with real OpenSearch indices."""
    runner = search_runner

    # Create two real indices
    current_search_client.indices.create(index=new_index_name1, body={"settings": {"number_of_shards": 1}})
    current_search_client.indices.create(index=new_index_name2, body={"settings": {"number_of_shards": 1}})

    # Add alias to the first index
    test_alias = "test-alias"
    current_search_client.indices.put_alias(index=new_index_name1, name=test_alias)

    # Switch alias to the second index
    res = runner.invoke(switch_index, [new_index_name1, new_index_name2], obj=app)
    assert res.exit_code == 0
    assert "Successfully switched" in res.output

    # Verify alias moved
    aliases = current_search_client.indices.get_alias(name=test_alias)
    assert new_index_name2 in aliases
    assert new_index_name1 not in aliases


def test_cli_search_switch_index_keeps_alias_properties(app, search_runner, new_index_name1, new_index_name2):
    """Switching moves the alias filter, routing and write index flag along."""
    for name in (new_index_name1, new_index_name2):
        current_search_client.indices.create(index=name)
    properties = {
        "filter": {"term": {"type": "book"}},
        "index_routing": "1",
        "search_routing": "1",
        "is_write_index": True,
    }
    current_search_client.indices.put_alias(index=new_index_name1, name="test-alias", body=properties)

    res = search_runner.invoke(switch_index, [new_index_name1, new_index_name2], obj=app)
    assert res.exit_code == 0, res.output

    aliases = current_search_client.indices.get_alias(name="test-alias")
    assert list(aliases) == [new_index_name2]
    assert aliases[new_index_name2]["aliases"]["test-alias"] == properties


@pytest.mark.parametrize(
    ("settings", "exit_code", "expected"),
    [
        (
            {"analysis": {"analyzer": {"custom": {"type": "custom", "tokenizer": "standard"}}}},
            0,
            "successfully updated",
        ),
        ({"index": {"number_of_shards": 2}}, 1, "final records-record-v1.0.0 setting [index.number_of_shards]"),
    ],
    ids=["applied", "refused"],
)
def test_cli_search_update_mapping_settings_reopens(
    app, search_runner, monkeypatch, tmp_path, new_index_name1, settings, exit_code, expected
):
    """Updating settings always reopens the index, and a refused update exits 1."""
    mapping = tmp_path / "mapping.json"
    mapping.write_text(json.dumps({"settings": settings, "mappings": {"properties": {"title": {"type": "text"}}}}))
    monkeypatch.setitem(current_search.aliases, "records", {new_index_name1: str(mapping)})
    current_search_client.indices.create(index=new_index_name1)

    res = search_runner.invoke(update_mapping, ["-a", "records", "--settings"], obj=app)

    assert res.exit_code == exit_code
    assert expected in res.output
    (status,) = current_search_client.cat.indices(index=new_index_name1, h="status", format="json")
    assert status["status"] == "open"


RESOURCE_COMMANDS = [
    (create_index, ["{resource}", "new-index"]),
    (move_index, ["{resource}", "old-index", "new-index", "--no-templates"]),
    (rebuild_index, ["{resource}", "--no-templates"]),
]


def _invoke_on_resource(runner, app, command, args, resource):
    return runner.invoke(command, [arg.format(resource=resource) for arg in args], obj=app)


@pytest.mark.parametrize(("command", "args"), RESOURCE_COMMANDS, ids=["create", "move", "rebuild"])
def test_cli_search_index_unknown_resource(app, search_runner, command, args):
    """An unknown resource exits 1 and lists the available ones."""
    res = _invoke_on_resource(search_runner, app, command, args, "nonexistent")
    assert res.exit_code == 1
    assert "Unknown resource(s): nonexistent." in res.output
    assert "Available: " in res.output


@pytest.mark.parametrize(("command", "args"), RESOURCE_COMMANDS, ids=["create", "move", "rebuild"])
def test_cli_search_index_resource_with_several_mappings(app, search_runner, monkeypatch, command, args):
    """A resource grouping several mappings is refused instead of using one of them."""
    mapping = next(iter(current_search.aliases["records"].values()))
    monkeypatch.setitem(current_search.aliases, "records", {"records-a": mapping, "records-b": mapping})
    res = _invoke_on_resource(search_runner, app, command, args, "records")
    assert res.exit_code == 1
    assert "Resource 'records' has several mappings (records-a, records-b)" in res.output
    assert not current_search_client.indices.exists(index="new-index")


def test_cli_search_update_mapping_unknown_resource(app, search_runner):
    """Updating the mapping of an unknown resource exits 1 instead of raising."""
    res = search_runner.invoke(update_mapping, ["-a", "records", "-a", "nonexistent"], obj=app)
    assert res.exit_code == 1
    assert "Unknown resource(s): nonexistent." in res.output


def test_cli_search_switch_index_missing_source(app, search_runner, new_index_name2):
    """Switching from an index that does not exist fails instead of reporting success."""
    current_search_client.indices.create(index=new_index_name2)
    res = search_runner.invoke(switch_index, ["no-such-index", new_index_name2], obj=app)
    assert res.exit_code == 1
    assert "ERROR SWITCH" in res.output


def _old_index():
    """Return a fixed past-dated index name for rebuild tests."""
    return "records-record-v1.0.0-20250101"


def _new_index():
    """Return the index name rebuild would create today."""
    registered = next(iter(current_search.aliases.get("records")))
    return f"{registered}-{datetime.now(UTC).strftime('%Y%m%d')}"


def test_rebuild_index_unknown_resource(rebuild_runner, app):
    """Rebuild exits 1 for an unknown alias."""
    res = rebuild_runner.invoke(rebuild_index, ["nonexistent"], obj=app)
    assert res.exit_code == 1
    assert "Unknown resource" in res.output


def test_rebuild_index_fresh(rebuild_runner, app):
    """Rebuild creates a fresh index and registers the alias when none exist."""
    res = rebuild_runner.invoke(rebuild_index, ["records", "--no-templates"], obj=app)
    assert res.exit_code == 0
    assert current_search_client.indices.exists_alias(name="records")


def test_rebuild_index_fresh_new_index_already_exists(rebuild_runner, app):
    """Rebuild exits 1 when the target index exists but the alias is missing."""
    current_search_client.indices.create(index=_new_index(), body={})
    res = rebuild_runner.invoke(rebuild_index, ["records", "--no-templates"], obj=app)
    assert res.exit_code == 1
    assert "already exists" in res.output


def test_rebuild_index_noop(rebuild_runner, app):
    """Rebuild is a no-op when the alias already points to today's index."""
    today_index = _new_index()
    current_search_client.indices.create(index=today_index, body={})
    current_search_client.indices.put_alias(index=today_index, name="records")
    res = rebuild_runner.invoke(rebuild_index, ["records", "--no-templates"], obj=app)
    assert res.exit_code == 0
    assert "Nothing to do" in res.output


def test_rebuild_index_new_already_exists(rebuild_runner, app):
    """Rebuild exits 1 when the new index already exists and the alias points elsewhere."""
    old = _old_index()
    current_search_client.indices.create(index=old, body={})
    current_search_client.indices.put_alias(index=old, name="records")
    current_search_client.indices.create(index=_new_index(), body={})
    res = rebuild_runner.invoke(rebuild_index, ["records", "--no-templates"], obj=app)
    assert res.exit_code == 1
    assert "already exists" in res.output


def test_rebuild_index_normal_confirm(rebuild_runner, app):
    """Rebuild switches alias and deletes old index when confirmed."""
    old = _old_index()
    current_search_client.indices.create(index=old, body={})
    current_search_client.indices.put_alias(index=old, name="records")
    res = rebuild_runner.invoke(
        rebuild_index,
        ["records", "--no-templates"],
        input="y\n",
        obj=app,
    )
    assert res.exit_code == 0
    assert not current_search_client.indices.exists(index=old)
    assert current_search_client.indices.exists(index=_new_index())
    assert current_search_client.indices.exists_alias(name="records")


def test_rebuild_index_keeps_the_source_when_not_waiting(rebuild_runner, app):
    """--interval 0 does not wait, so it must not switch nor delete anything."""
    old = _old_index()
    current_search_client.indices.create(index=old, body={})
    current_search_client.indices.put_alias(index=old, name="records")
    res = rebuild_runner.invoke(
        rebuild_index,
        ["records", "--no-templates", "--interval", "0"],
        obj=app,
    )
    assert res.exit_code == 0
    assert "Not waiting for the task" in res.output
    assert current_search_client.indices.exists(index=old)
    assert list(current_search_client.indices.get_alias(name="records")) == [old]


def test_rebuild_index_normal_abort(rebuild_runner, app):
    """Rebuild leaves cluster unchanged when the user declines the confirmation."""
    old = _old_index()
    current_search_client.indices.create(index=old, body={})
    current_search_client.indices.put_alias(index=old, name="records")
    res = rebuild_runner.invoke(
        rebuild_index,
        ["records", "--no-templates"],
        input="n\n",
        obj=app,
    )
    assert res.exit_code == 0
    assert current_search_client.indices.exists(index=old)
    alias_targets = list(current_search_client.indices.get_alias(name="records").keys())
    assert alias_targets == [old]


def test_rebuild_index_inplace(rebuild_runner, app):
    """--inplace rebuilds under the same name: alias returns to old, temp deleted."""
    old = _old_index()
    current_search_client.indices.create(index=old, body={})
    current_search_client.indices.put_alias(index=old, name="records")
    res = rebuild_runner.invoke(
        rebuild_index,
        ["records", "--no-templates", "--inplace"],
        input="y\ny\n",
        obj=app,
    )
    assert res.exit_code == 0
    assert current_search_client.indices.exists(index=old)
    alias_targets = list(current_search_client.indices.get_alias(name="records").keys())
    assert alias_targets == [old]
    temp_indices = list(current_search_client.indices.get(f"{old}-tmp-*").keys())
    assert not temp_indices


def test_rebuild_index_inplace_abort_second_confirm(rebuild_runner, app):
    """--inplace abort at final confirm: alias stays on temp, old index recreated but not live."""
    old = _old_index()
    current_search_client.indices.create(index=old, body={})
    current_search_client.indices.put_alias(index=old, name="records")
    res = rebuild_runner.invoke(
        rebuild_index,
        ["records", "--no-templates", "--inplace"],
        input="y\nn\n",
        obj=app,
    )
    assert res.exit_code == 0
    temp_indices = list(current_search_client.indices.get(f"{old}-tmp-*").keys())
    assert len(temp_indices) == 1
    alias_targets = list(current_search_client.indices.get_alias(name="records").keys())
    assert alias_targets == temp_indices
    assert current_search_client.indices.exists(index=old)


class _FakeTasks:
    """Tasks API returning canned responses and recording the calls."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, task, **kwargs):
        """Record the call and return (or raise) the next canned response."""
        self.calls.append((task, kwargs))
        res = self.responses.pop(0)
        if isinstance(res, Exception):
            raise res
        return res


def _fake_watch(monkeypatch, responses):
    """Install a fake tasks API and a fake sleep, return both recorders."""
    index_cli = sys.modules[_watch_reindex_task.__module__]
    tasks = _FakeTasks(responses)
    sleeps = []
    monkeypatch.setattr(index_cli, "current_search_client", SimpleNamespace(tasks=tasks))
    monkeypatch.setattr(index_cli.time, "sleep", sleeps.append)
    return tasks, sleeps


def test_watch_reindex_task_polls_without_server_timeout(monkeypatch, capsys):
    """The interval paces the client loop, it is never sent to Search."""
    tasks, sleeps = _fake_watch(
        monkeypatch,
        [
            {"completed": False, "task": {"status": {"created": 10, "total": 30}}},
            {"completed": False, "task": {"status": {"created": 20, "total": 30}}},
            {"completed": True, "response": {}},
        ],
    )

    assert _watch_reindex_task("task-1", 5, verbose=True)
    assert [kwargs for _, kwargs in tasks.calls] == [{}, {}, {}]
    assert sleeps == [5, 5]
    output = capsys.readouterr().out
    assert "task-1 0 seconds ... 10/30" in output
    assert "task-1 5 seconds ... 20/30" in output
    assert "Finished task: task-1 10 seconds." in output


@pytest.mark.parametrize(
    "response",
    [
        {"completed": True, "response": {"failures": ["boom"]}},
        {"completed": True, "error": {"type": "search_phase_execution_exception"}},
    ],
    ids=["failures", "error"],
)
def test_watch_reindex_task_failures(monkeypatch, capsys, response):
    """A task reporting failures or an error makes the watch return False."""
    _fake_watch(monkeypatch, [response])
    assert not _watch_reindex_task("task-2", 5, verbose=False)
    assert "ERROR REINDEX" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (NotFoundError(404, "resource_not_found_exception", {}), "task task-3 not found"),
        (RequestError(400, "index_closed_exception", {}), "task task-3 cannot be read"),
    ],
    ids=["not-found", "tasks-index-closed"],
)
def test_watch_reindex_task_unknown_outcome(monkeypatch, capsys, error, expected):
    """A task that cannot be read is never taken for a success."""
    _fake_watch(monkeypatch, [error])
    assert not _watch_reindex_task("task-3", 5, verbose=False)
    assert expected in capsys.readouterr().out


def test_watch_reindex_task_propagates_other_errors(monkeypatch):
    """Any other request error is not swallowed."""
    _fake_watch(monkeypatch, [RequestError(400, "illegal_argument_exception", {})])
    with pytest.raises(RequestError):
        _watch_reindex_task("task-5", 5, verbose=False)
