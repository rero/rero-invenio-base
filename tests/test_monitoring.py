# SPDX-FileCopyrightText: Fondation RERO+
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Test the monitoring API, REST views and commands."""

import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from time import sleep
from types import SimpleNamespace
from unittest import mock

import pytest
from click.testing import CliRunner
from flask_principal import RoleNeed
from flask_security import AnonymousUser
from invenio_accounts.models import Role, User
from invenio_cache.lock import CachedMutex
from invenio_pidstore.models import PersistentIdentifier, PIDStatus
from invenio_search import current_search_client
from redis import RedisError

from rero_invenio_base.cli.monitoring import (
    db_connection_counts_cli,
    search_db_missing,
)
from rero_invenio_base.cli.monitoring import (
    redis as redis_cli,
)
from rero_invenio_base.cli.monitoring import (
    search_db_counts as search_db_counts_cli,
)
from rero_invenio_base.cli.monitoring import (
    timestamps as timestamps_cli,
)
from rero_invenio_base.modules.monitoring import api, views
from rero_invenio_base.modules.monitoring.api import (
    Monitoring,
    db_connection_counts,
    db_connections,
    get_timestamp,
    get_timestamps,
    harvests,
    queues,
    redis_info,
    search_nodes,
    set_timestamp,
    settimestamp,
    snapshots,
)

INDEX = "monitoring-records"


@pytest.fixture
def records(app, db, search, monkeypatch):
    """Index `rec` records: 1 in both, 2 in the database only, 3 in the index only, 4 indexed twice.

    `rec_no_db` reads the same index, as a type without records in the database.
    """
    monkeypatch.setitem(
        app.config,
        "RERO_INVENIO_BASE_MONITORING_ENDPOINTS",
        {"rec": {"pid_type": "rec", "index": INDEX}, "rec_no_db": {"pid_type": "nodb", "index": INDEX}},
    )
    monkeypatch.setitem(app.config, "RERO_INVENIO_BASE_MONITORING_NO_DB", ["rec_no_db"])
    current_search_client.indices.delete(index=INDEX, ignore=[404])
    for pid in ("1", "2", "4"):
        PersistentIdentifier.create("rec", pid, status=PIDStatus.REGISTERED)
    db.session.commit()
    created = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    for doc_id, pid in (("a", "1"), ("b", "3"), ("c", "4"), ("d", "4")):
        current_search_client.index(index=INDEX, id=doc_id, body={"pid": pid, "_created": created})
    current_search_client.indices.refresh(index=INDEX)
    yield
    current_search_client.indices.delete(index=INDEX, ignore=[404])
    PersistentIdentifier.query.filter_by(pid_type="rec").delete()
    db.session.commit()


def test_monitoring_counts(records):
    """The counts and the differing pids of each type, the types without database counted in the index only."""
    monitoring = Monitoring(time_delta=0)
    info = monitoring.info()
    assert info["rec"] == {"index": INDEX, "db": 3, "search": 4, "db-search": -1}
    assert info["rec_no_db"] == {"index": INDEX, "db": 0, "search": 4, "db-search": 0}
    assert monitoring.get_search_db_missing_pids("rec") == (["3"], ["2"], ["4"])
    assert monitoring.missing("rec") == {"DB": ["3"], "search": ["2"], "search duplicate": ["4"]}
    assert monitoring.check() == {"rec": {"db-search": -1}}
    with pytest.raises(KeyError):
        monitoring.missing("unknown")
    with pytest.raises(ValueError, match="rec_no_db are not kept in the database"):
        monitoring.missing("rec_no_db")


def test_monitoring_ignores_recent_records(records):
    """The records created during the delay are not counted."""
    assert Monitoring(time_delta=120).info()["rec"]["search"] == 0


def test_monitoring_difference_on_equal_counts(records, db):
    """With equal counts, the differing pids are listed."""
    PersistentIdentifier.create("rec", "5", status=PIDStatus.REGISTERED)
    db.session.commit()
    info = Monitoring(time_delta=0).info(difference_db_search=True)["rec"]
    assert info == {"index": INDEX, "db": 4, "search": 4, "db-search": 0, "db-": ["2", "5"], "search-": ["3"]}
    assert Monitoring(time_delta=0).check(difference_db_search=True) == {"rec": {"db-": 2, "search-": 1}}


def test_monitoring_missing_index(app, db, monkeypatch):
    """A missing index counts 0 documents, and is reported even without records in the database."""
    monkeypatch.setitem(
        app.config, "RERO_INVENIO_BASE_MONITORING_ENDPOINTS", {"rec": {"pid_type": "rec", "index": "none"}}
    )
    assert Monitoring(time_delta=0).get_search_count("none") is None
    assert Monitoring(time_delta=0).info()["rec"] == {
        "index": "none",
        "db": 0,
        "search": 0,
        "db-search": 0,
        "index_missing": True,
    }
    assert Monitoring(time_delta=0).check() == {"rec": {"index_missing": 1}}

    monkeypatch.setitem(app.config, "RERO_INVENIO_BASE_MONITORING_NO_DB", ["rec"])
    assert Monitoring(time_delta=0).check() == {}


def _execute(*answers):
    """Fake the database answers, one list of rows per query."""
    results = [
        mock.MagicMock(one=lambda rows=rows: rows[0], __iter__=lambda _, rows=rows: iter(rows)) for rows in answers
    ]
    return mock.patch.object(api.db.session, "execute", side_effect=results)


COUNTS = ([(100, 10, 3, 87)], [(2, 4000, 123)])
COUNTS_DATA = {
    "max": 100,
    "used": 10,
    "reserved_for_super": 3,
    "free": 87,
    "idle_in_transaction": 2,
    "oldest_transaction": 4000,
    "size": 123,
}


def test_db_connections(app):
    """The connection counts and the connection details by backend pid."""
    with _execute(*COUNTS):
        assert db_connection_counts() == COUNTS_DATA
    row = (42, "app", "10.0.0.1", 5432, "b", "x", "q", None, "active", "SELECT 1")
    with _execute([row]):
        assert db_connections() == {
            42: dict(zip(api.DB_CONNECTION_FIELDS, row[1:])),
        }


def test_redis_info(app, monkeypatch):
    """Each instance with a Redis URL is reported, a failing one with its error."""
    monkeypatch.setitem(
        app.config,
        "RERO_INVENIO_BASE_MONITORING_REDIS",
        {"sessions": "SESSIONS_URL", "cache": "CACHE_URL", "none": "NO_URL"},
    )
    monkeypatch.setitem(app.config, "SESSIONS_URL", "redis://sessions")
    monkeypatch.setitem(app.config, "CACHE_URL", "redis://cache")

    class Client:
        def __init__(self, url, **kwargs):
            self.url = url

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def info(self):
            if self.url == "redis://cache":
                raise RedisError("down")
            return {"redis_version": "8"}

    monkeypatch.setattr(api.Redis, "from_url", Client)
    assert redis_info() == {
        "sessions": {"name": "sessions", "redis_version": "8"},
        "cache": {"name": "cache", "status": "error", "error": "down"},
    }


def test_timestamps(app):
    """The recorded events keep their details, with the time as text and as Unix time."""

    @settimestamp
    def harvest():
        return 3

    set_timestamp("claims-creation", count=2)
    assert harvest() == 3
    assert get_timestamp("claims-creation")["count"] == 2
    assert get_timestamp("unknown") is None
    events = get_timestamps()
    assert events["claims_creation"]["name"] == "claims-creation"
    assert events["harvest"]["result"] == 3
    utctime = datetime.strptime(events["harvest"]["utctime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    assert events["harvest"]["unixtime"] == int(utctime.timestamp())
    assert 0 <= events["harvest"]["age"] < 60


def test_timestamps_concurrent(app, monkeypatch):
    """Events recorded at the same time are all kept."""
    cache_get = api.current_cache.get

    def slow_get(key):
        value = cache_get(key)
        sleep(0.02)
        return value

    monkeypatch.setattr(api, "current_cache", SimpleNamespace(get=slow_get, set=api.current_cache.set))

    def record(number):
        with app.app_context():
            set_timestamp(f"concurrent-{number}")

    with ThreadPoolExecutor(5) as executor:
        list(executor.map(record, range(5)))
    assert {f"concurrent_{number}" for number in range(5)} <= set(get_timestamps())


def test_timestamps_lock_not_released(app, monkeypatch):
    """A lock that stays taken delays the record of an event, without losing it or raising."""
    monkeypatch.setattr(api, "TIMESTAMPS_LOCK_WAIT", 0.1)
    lock = CachedMutex("timestamps_lock")
    lock.acquire(timeout=60)
    set_timestamp("locked")
    assert get_timestamp("locked")
    # the lock of the other process is left alone
    assert lock.exists()
    lock.release()


def test_timestamps_expired_lock(app, monkeypatch):
    """A process slower than the expiration of its lock leaves the lock of the next one alone."""
    monkeypatch.setattr(api, "TIMESTAMPS_LOCK_TIMEOUT", 0)
    lock = CachedMutex("timestamps_lock")
    with api._timestamps_lock():
        api.current_cache.delete("timestamps_lock")
        lock.acquire(timeout=60)
    assert lock.exists()
    lock.release()


def test_timestamps_cache_failure(app, monkeypatch):
    """A cache that does not answer never makes the recorded task fail."""

    @settimestamp
    def harvest():
        return 3

    monkeypatch.setattr(api.CachedMutex, "acquire", mock.Mock(side_effect=RedisError("down")))
    assert harvest() == 3
    monkeypatch.undo()
    monkeypatch.setattr(api, "current_cache", mock.Mock(get=mock.Mock(side_effect=RedisError("down"))))
    assert harvest() == 3


@pytest.fixture
def monitoring_user(monkeypatch):
    """Let the requests in as a user with the monitoring role, whose id is not its name as in our databases."""
    # a managed role would get its name as id
    role = Role(is_managed=False, id="3", name="monitoring")
    user = User(active=True, roles=[role])
    user.superuser = False

    def permission(*needs):
        # like Invenio: the roles are known by id, and the superusers are always let in
        provides = {RoleNeed(role.id) for role in user.roles}
        return SimpleNamespace(can=lambda: user.superuser or not provides.isdisjoint(needs))

    monkeypatch.setattr(views, "current_user", user)
    monkeypatch.setattr(views, "Permission", permission)
    return user


def test_views_permission(client, monitoring_user, monkeypatch):
    """The monitoring role and the superusers are let in, the other users get a 403, anonymous requests a 401."""
    monkeypatch.setattr(views, "search_health", dict)
    assert client.get("/monitoring/search").status_code == 200

    monitoring_user.roles = [Role(name="other")]
    assert client.get("/monitoring/search").status_code == 403

    monitoring_user.superuser = True
    assert client.get("/monitoring/search").status_code == 200

    monkeypatch.setattr(views, "current_user", AnonymousUser())
    assert client.get("/monitoring/search").status_code == 401


def test_views_counts(client, records, monitoring_user):
    """The counts, their check and the missing pids, as Zabbix reads them."""
    res = client.get("/monitoring/search_db_counts?delay=0")
    assert res.json["data"]["rec"] == {"index": INDEX, "db": 3, "search": 4, "db-search": -1}
    res = client.get("/monitoring/check_search_db_counts?delay=0")
    assert res.json["data"] == {"status": "red"}
    (error,) = res.json["errors"]
    assert error["code"] == "DB_SEARCH_COUNTER_MISMATCH"
    assert error["details"] == "There are 1 items from rec missing in DB."
    assert error["links"]["about"] == "http://localhost/monitoring/check_search_db_counts?delay=0"
    # The link keeps the delay of the check, so that it shows the same pids.
    assert error["links"]["rec"] == "http://localhost/monitoring/missing_pids/rec?delay=0"
    res = client.get(error["links"]["rec"])
    assert res.json == {"data": {"DB": ["3"], "search": ["2"], "search duplicate": ["4"]}}
    res = client.get("/monitoring/missing_pids/unknown")
    assert res.status_code == 404
    assert res.json["error"]["code"] == "DOCUMENT_TYPE_NOT_FOUND"
    res = client.get("/monitoring/missing_pids/rec_no_db")
    assert res.status_code == 400
    assert res.json["error"]["code"] == "DOCUMENT_TYPE_WITHOUT_DB"


def test_views_missing_index(client, app, db, monitoring_user, monkeypatch):
    """A missing index makes the check red."""
    monkeypatch.setitem(
        app.config, "RERO_INVENIO_BASE_MONITORING_ENDPOINTS", {"rec": {"pid_type": "rec", "index": "none"}}
    )
    res = client.get("/monitoring/check_search_db_counts?delay=0")
    assert res.json["data"] == {"status": "red"}
    (error,) = res.json["errors"]
    assert error["code"] == "SEARCH_INDEX_MISSING"
    assert error["details"] == "The index of rec does not exist."


def test_views_green(client, app, db, search, monitoring_user, monkeypatch):
    """Without differences, the check is green."""
    monkeypatch.setitem(app.config, "RERO_INVENIO_BASE_MONITORING_ENDPOINTS", {})
    assert client.get("/monitoring/check_search_db_counts").json == {"data": {"status": "green"}}


def test_views_services(client, app, monitoring_user, monkeypatch):
    """The database, search, Redis and timestamp routes wrap their data."""
    with _execute(*COUNTS):
        res = client.get("/monitoring/db_connection_counts")
    assert res.json == {"data": COUNTS_DATA}
    monkeypatch.setattr(views, "search_health", lambda: {"status": "green"})
    assert client.get("/monitoring/search").json == {"data": {"status": "green"}}
    monkeypatch.setattr(views, "search_indices", lambda: {"records": {"index": "records"}})
    assert client.get("/monitoring/search_indices").json == {"data": {"records": {"index": "records"}}}
    monkeypatch.setattr(views, "search_nodes", lambda: {"node-1": {"name": "node-1"}})
    assert client.get("/monitoring/search_nodes").json == {"data": {"node-1": {"name": "node-1"}}}
    monkeypatch.setattr(views, "redis_info", lambda: {"sessions": {"name": "sessions"}})
    assert client.get("/monitoring/redis").json == {"data": {"sessions": {"name": "sessions"}}}
    set_timestamp("sync")
    assert client.get("/monitoring/timestamps").json["data"]["sync"]["name"] == "sync"


def test_views_database_error(client, monitoring_user):
    """A database error is answered with a 500."""
    with mock.patch.object(api.db.session, "execute", side_effect=api.db.exc.SQLAlchemyError("gone")):
        res = client.get("/monitoring/db_connection_counts")
    assert res.status_code == 500
    assert res.json["error"]["code"] == "DATABASE_ERROR"


def test_cli(app, records, monkeypatch):
    """The commands print the counts, the missing pids, the connections, Redis and the events."""
    res = CliRunner().invoke(search_db_counts_cli, ["-d", "0", "-m"])
    assert res.exit_code == 0, res.output
    assert "rec missing in DB: 3" in res.output
    res = CliRunner().invoke(search_db_missing, ["unknown"])
    assert res.exit_code == 1
    assert "Document type not found: unknown" in res.output
    with _execute(*COUNTS):
        res = CliRunner().invoke(db_connection_counts_cli)
    assert res.output.startswith("max: 100, used: 10, reserved_for_super: 3, free: 87, idle_in_transaction: 2")
    monkeypatch.setattr(sys.modules[redis_cli.callback.__module__], "redis_info", lambda: {"cache": {"name": "cache"}})
    assert "[cache]" in CliRunner().invoke(redis_cli).output
    set_timestamp("sync", count=1)
    assert ": sync count=1 | name=sync" in CliRunner().invoke(timestamps_cli).output


def test_snapshots(app, monkeypatch):
    """The last successful and failed snapshots of each repository, with their age, and the policies."""
    now = int(datetime.now(UTC).timestamp())
    rows = [
        {"id": "daily-1", "status": "SUCCESS", "end_epoch": str(now - 7200)},
        {"id": "daily-2", "status": "FAILED", "end_epoch": str(now - 3600)},
        {"id": "daily-3", "status": "IN_PROGRESS", "end_epoch": "0"},
    ]
    client = mock.MagicMock()
    client.snapshot.get_repository.return_value = {"prod": {}, "empty": {}}
    client.cat.snapshots.side_effect = lambda repository, **_: rows if repository == "prod" else []
    client.transport.perform_request.return_value = {"policies": [{"_id": "daily", "sm_policy": {"enabled": True}}]}
    monkeypatch.setattr(api, "current_search_client", client)
    data = snapshots()
    prod = data["repositories"]["prod"]
    assert (prod["count"], prod["last_success"], prod["last_failure"]) == (3, "daily-1", "daily-2")
    assert 7200 <= prod["last_success_age"] < 7260
    assert data["repositories"]["empty"]["last_success_age"] is None
    assert data["policies"] == {"daily": {"name": "daily", "enabled": True}}

    # a repository that cannot be read does not hide the others
    def cat_snapshots(repository, **_):
        if repository == "empty":
            raise api.search.TransportError(500, "repository_exception", {})
        return rows

    client.cat.snapshots.side_effect = cat_snapshots
    data = snapshots()
    assert data["repositories"]["prod"]["count"] == 3
    assert data["repositories"]["empty"]["status"] == "error"
    assert "repository_exception" in data["repositories"]["empty"]["error"]
    assert data["policies"]

    client.transport.perform_request.side_effect = api.search.NotFoundError(404, "no plugin", {})
    assert snapshots()["policies"] == {}


def test_search_nodes(app, search):
    """Each search node is reported with numbers, the old generation being absent from some collectors."""
    nodes = search_nodes()
    assert nodes
    for name, node in nodes.items():
        assert node.pop("name") == name
        old_gc = (node.pop("gc_old_count"), node.pop("gc_old_time_ms"))
        assert all(value is None or isinstance(value, int) for value in old_gc)
        assert all(isinstance(value, (int, float)) for value in node.values())


def test_queues(app, monkeypatch):
    """The Celery, indexer and configured queues known to the broker, with their messages and consumers."""
    monkeypatch.setitem(app.config, "RERO_INVENIO_BASE_MONITORING_QUEUES", ["bulk_index", "unknown"])
    monkeypatch.setitem(app.config, "INDEXER_MQ_QUEUE", SimpleNamespace(name="indexer"))
    depths = {"celery": (0, 4), "indexer": (2235, 0), "bulk_index": (0, 6)}

    class Channel:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def queue_declare(self, name, passive):
            if name not in depths:
                raise KeyError(name)
            return SimpleNamespace(message_count=depths[name][0], consumer_count=depths[name][1])

    connection = mock.MagicMock(channel=Channel, channel_errors=(KeyError,))
    connection.__enter__.return_value = connection
    celery = SimpleNamespace(conf=SimpleNamespace(task_default_queue="celery", task_queues=None))
    celery.connection = lambda: connection
    monkeypatch.setattr(api, "celery_app", celery)
    assert queues() == {name: {"name": name, "messages": m, "consumers": c} for name, (m, c) in depths.items()}


def test_harvests(app, monkeypatch):
    """The last run of each OAI source, nothing without invenio-oaiharvester."""
    lastrun = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=2)
    sources = [SimpleNamespace(name="agents.gnd", lastrun=lastrun), SimpleNamespace(name="new", lastrun=None)]
    models = SimpleNamespace(OAIHarvestConfig=SimpleNamespace(query=SimpleNamespace(all=lambda: sources)))
    monkeypatch.setitem(sys.modules, "invenio_oaiharvester.models", models)
    data = harvests()
    assert data["agents.gnd"]["lastrun"] == lastrun.isoformat()
    assert 172800 <= data["agents.gnd"]["age"] < 172860
    assert data["new"] == {"name": "new", "lastrun": None, "age": None}
    monkeypatch.setitem(sys.modules, "invenio_oaiharvester.models", None)
    assert harvests() == {}


def test_views_watch(client, monitoring_user, monkeypatch):
    """The snapshot, queue and harvest routes wrap their data."""
    for name in ("snapshots", "queues", "harvests"):
        monkeypatch.setattr(views, name, lambda name=name: {name: {}})
        assert client.get(f"/monitoring/{name}").json == {"data": {name: {}}}
