# SPDX-FileCopyrightText: Fondation RERO+
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Test the database scheduler and its command-line utilities."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from celery import current_app as current_celery
from celery.schedules import crontab
from click.testing import CliRunner
from flask import current_app

from rero_invenio_base.cli.scheduler import enable_tasks, info, init
from rero_invenio_base.modules.scheduler import ModelEntry, current_scheduler

TASK = "rero_invenio_base.modules.tasks.run_on_worker"


@pytest.fixture(scope="module")
def app_config(app_config):
    """One task switched off in the configuration, one with no enabled state."""
    app_config["CELERY_BEAT_SCHEDULE"] = {
        "indexer": {"task": TASK, "schedule": timedelta(minutes=60), "enabled": False},
        "monitor": {"task": TASK, "schedule": timedelta(minutes=1)},
    }
    return app_config


@pytest.fixture
def scheduler(appctx):
    """Scheduler holding the tasks of the configuration only."""
    current_scheduler.reset()
    current_scheduler.setup_schedule()
    return current_scheduler


def _display(name, freq, enabled):
    return f"- {name} = {TASK} | <freq: {freq}> | kwargs:{{}} | enabled:{enabled}"


INDEXER_OFF = _display("indexer", "1.00 hour", False)
INDEXER_ON = _display("indexer", "1.00 hour", True)
MONITOR_ON = _display("monitor", "1.00 minute", True)


def test_scheduler_stores_the_configuration(scheduler):
    """A task is enabled unless its configuration switches it off."""
    assert scheduler.display_all() == [INDEXER_OFF, MONITOR_ON]
    assert list(scheduler.all_as_schedule()) == ["monitor"]


def test_scheduler_switches_tasks(scheduler):
    """A task is switched on and off, an unknown name changes nothing."""
    scheduler.set_entry_enabled("indexer", True)
    scheduler.set_entry_enabled("unknown", True)
    assert scheduler.display_all() == [INDEXER_ON, MONITOR_ON]
    assert scheduler.get("unknown") is None

    scheduler.set_enable_all(False)
    assert scheduler.all_as_schedule() == {}


def test_scheduler_keeps_result_expiry(scheduler):
    """No cleanup task is stored, and the results still expire in the result backend."""
    expires = current_celery.conf.result_expires
    current_scheduler.setup_schedule()
    assert "celery.backend_cleanup" not in current_scheduler.all_as_schedule(all_models=True)
    assert expires
    assert current_celery.conf.result_expires == expires


def test_scheduler_reset_removes_disabled_tasks(scheduler):
    """A reset removes the disabled tasks too."""
    scheduler.reset()
    assert scheduler.display_all() == []


def test_scheduler_applies_config_changes(scheduler, monkeypatch):
    """A changed schedule reaches the database, the enabled state is kept."""
    scheduler.set_entry_enabled("indexer", True)
    schedule = {**current_app.config["CELERY_BEAT_SCHEDULE"]}
    schedule["indexer"] = {**schedule["indexer"], "schedule": timedelta(minutes=30)}
    monkeypatch.setitem(current_app.config, "CELERY_BEAT_SCHEDULE", schedule)

    current_scheduler.setup_schedule()
    assert current_scheduler.display_all() == [_display("indexer", "30.00 minutes", True), MONITOR_ON]


def test_scheduler_removes_unconfigured_tasks(scheduler, monkeypatch):
    """A task renamed in the configuration replaces the stored one, the others keep their enabled state."""
    scheduler.set_entry_enabled("monitor", False)
    schedule = {**current_app.config["CELERY_BEAT_SCHEDULE"]}
    schedule["reindexer"] = schedule.pop("indexer")
    monkeypatch.setitem(current_app.config, "CELERY_BEAT_SCHEDULE", schedule)

    current_scheduler.setup_schedule()
    assert current_scheduler.display_all() == [
        _display("monitor", "1.00 minute", False),
        _display("reindexer", "1.00 hour", False),
    ]


def test_scheduler_replaces_task_expiry(scheduler, monkeypatch):
    """An expiry changed from a duration to seconds replaces the stored one."""
    schedule = {**current_app.config["CELERY_BEAT_SCHEDULE"]}
    for expires in (timedelta(minutes=5), 60):
        schedule["monitor"] = {**schedule["monitor"], "options": {"expires": expires}}
        monkeypatch.setitem(current_app.config, "CELERY_BEAT_SCHEDULE", schedule)
        current_scheduler.setup_schedule()
    model = current_scheduler.get("monitor").model
    assert (model.expires, model.expire_seconds) == (None, 60)


def test_scheduler_skips_broken_task(scheduler, monkeypatch):
    """A task that cannot be loaded leaves the others scheduled, and can still be switched on and off."""
    init_entry = ModelEntry.__init__

    def broken_init(self, model, *args, **kwargs):
        if model.name == "indexer":
            raise RuntimeError("broken task")
        init_entry(self, model, *args, **kwargs)

    monkeypatch.setattr(ModelEntry, "__init__", broken_init)
    assert list(scheduler.all_as_schedule(all_models=True)) == ["monitor"]
    scheduler.set_entry_enabled("indexer", True)
    monkeypatch.undo()
    assert scheduler.display_all() == [INDEXER_ON, MONITOR_ON]


@pytest.fixture
def missed_run(scheduler, monkeypatch):
    """Name of a daily task, whose last run was two days ago and whose planned run was three hours ago."""
    planned = datetime.now(current_celery.timezone) - timedelta(hours=3)
    daily = {"task": TASK, "schedule": crontab(minute=planned.minute, hour=planned.hour)}
    monkeypatch.setitem(current_app.config, "CELERY_BEAT_SCHEDULE", {"daily": daily})
    current_scheduler.setup_schedule()
    entry = current_scheduler.get("daily")
    entry.model.last_run_at = datetime.now(UTC) - timedelta(days=2)
    entry.save()
    return "daily"


def test_scheduler_enabled_task_waits_for_its_next_run(missed_run):
    """A task switched on again does not make up for the runs missed while it was off."""
    # Switching on a task that is on already keeps its missed run.
    current_scheduler.set_entry_enabled(missed_run, True)
    assert current_scheduler.get(missed_run).is_due().is_due

    current_scheduler.set_entry_enabled(missed_run, False)
    current_scheduler.set_entry_enabled(missed_run, True)
    assert not current_scheduler.get(missed_run).is_due().is_due


def test_scheduler_enabled_interval_task_waits_a_full_interval(scheduler):
    """An overdue interval task switched on again is due one interval later."""
    entry = scheduler.get("monitor")
    entry.model.last_run_at = datetime.now(UTC) - timedelta(hours=1)
    entry.save()
    assert scheduler.get("monitor").is_due().is_due

    scheduler.set_entry_enabled("monitor", False)
    scheduler.set_entry_enabled("monitor", True)
    entry = scheduler.get("monitor")
    assert not entry.is_due().is_due
    for seconds, is_due in ((50, False), (20, True)):
        entry.last_run_at -= timedelta(seconds=seconds)
        assert entry.is_due().is_due is is_due


def test_scheduler_without_deadline_setting(missed_run):
    """The tasks are scheduled with a Celery before 5.3, which does not know the deadline."""
    entry = current_scheduler.get(missed_run)
    entry.app = SimpleNamespace(conf={})
    assert entry.is_due().is_due


@pytest.mark.parametrize(("hours", "is_due"), [(None, True), (4, True), (1, False)])
def test_scheduler_skips_runs_past_the_deadline(missed_run, monkeypatch, hours, is_due):
    """A run missed while beat was down is started within the deadline only, or always without one."""
    # Loaded without a deadline, as before a pause of beat: the entry is not loaded again after it.
    entry = current_scheduler.get(missed_run)
    deadline = hours and hours * 3600
    monkeypatch.setitem(current_celery.conf, "beat_cron_starting_deadline", deadline)
    assert entry.is_due().is_due is is_due


def test_scheduler_skipped_run_does_not_block_the_others(missed_run, monkeypatch):
    """A task whose run is skipped leaves the front of the queue, the only place where beat looks for a due task."""
    monitor = {"task": TASK, "schedule": timedelta(minutes=1)}
    monkeypatch.setitem(current_app.config["CELERY_BEAT_SCHEDULE"], "monitor", monitor)
    current_scheduler.setup_schedule()
    scheduler = current_scheduler._get_current_object()
    # no connection to the message queue
    monkeypatch.setitem(scheduler.__dict__, "producer", None)
    sent = []
    monkeypatch.setattr(scheduler, "apply_entry", lambda entry, **kwargs: sent.append(entry.name))
    scheduler.old_schedulers = scheduler.schedule
    scheduler.populate_heap()
    assert scheduler._heap[0].entry.name == missed_run

    monkeypatch.setitem(current_celery.conf, "beat_cron_starting_deadline", 3600)
    assert scheduler.tick() == 0
    assert scheduler._heap[0].entry.name == "monitor"
    assert sent == []


def test_scheduler_cli(scheduler):
    """The commands store, switch and display the tasks."""
    runner = CliRunner()
    res = runner.invoke(init, ["--reset", "--verbose"])
    assert res.output.splitlines() == ["Reset DB scheduler!", INDEXER_OFF, MONITOR_ON]

    res = runner.invoke(enable_tasks, ["--all", "--verbose"])
    assert res.output.splitlines() == ["Scheduler tasks enabled:", INDEXER_ON, MONITOR_ON]

    res = runner.invoke(enable_tasks, ["--name", "indexer", "--name", "unknown", "--disable", "--verbose"])
    assert res.output.splitlines() == ["Scheduler tasks enabled:", INDEXER_OFF, "Not found entry: unknown"]

    res = runner.invoke(enable_tasks, ["--name", "unknown"])
    assert res.output.splitlines() == ["Not found entry: unknown"]

    res = runner.invoke(info)
    assert res.output.splitlines() == ["Scheduled tasks:", INDEXER_OFF, MONITOR_ON]
