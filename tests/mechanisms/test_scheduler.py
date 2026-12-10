import json
from datetime import datetime, timedelta

import pytest
from python_agent.mechanisms.scheduler import Scheduler, cron_matches, validate_cron


def test_cron_fields_and_dom_dow_or():
    assert validate_cron("*/5 0-23 1,15 * 0") is None
    assert validate_cron("*/0 * * * *")
    assert validate_cron("60 * * * *")
    assert validate_cron("* * * *")
    assert cron_matches("0 10 1 * 1", datetime(2026, 11, 2, 10, 0))  # Monday, not first.
    assert cron_matches("0 10 1 * 1", datetime(2026, 11, 1, 10, 0))  # First, not Monday.
    assert not cron_matches("0 10 1 * 1", datetime(2026, 11, 3, 10, 0))


def test_one_shot_delivery_survives_restart_and_failed_model(tmp_path):
    scheduler = Scheduler(tmp_path)
    job = scheduler.schedule_job("* * * * *", "run", recurring=False, durable=True)
    scheduler.tick(datetime(2026, 11, 2, 10, 0))
    assert json.loads(scheduler.path.read_text())[0]["pending_delivery"] is True
    assert [j.id for j in scheduler.consume_queue()] == [job.id]
    restarted = Scheduler(tmp_path)
    delivery = restarted.consume_queue()
    restarted.tick(datetime(2026, 11, 2, 10, 1))
    assert not restarted.has_pending()
    restarted.restore(delivery)
    restarted.restore(delivery)
    assert len(restarted.consume_queue()) == 1
    restarted.acknowledge(delivery)
    assert job.id not in Scheduler(tmp_path).jobs
    assert json.loads(scheduler.path.read_text()) == []


def test_recurring_minute_dedup_cancel_and_session_scope(tmp_path):
    scheduler = Scheduler(tmp_path)
    now = datetime(2026, 11, 2, 10, 0)
    job = scheduler.schedule_job("* * * * *", "run")
    scheduler.tick(now)
    scheduler.tick(now)
    assert len(scheduler.consume_queue()) == 1
    scheduler.tick(now + timedelta(minutes=1))
    assert scheduler.has_pending()
    assert "Cancelled" in scheduler.cancel_job(job.id)
    assert not scheduler.has_pending()
    assert Scheduler(tmp_path).jobs == {}
    scheduler.start()
    thread = scheduler._thread
    scheduler.start()
    assert scheduler._thread is thread
    scheduler.close()
    assert not thread.is_alive()


def test_failed_persist_does_not_expose_delivery(tmp_path, monkeypatch):
    scheduler = Scheduler(tmp_path)
    job = scheduler.schedule_job("* * * * *", "run", recurring=False, durable=True)
    def fail():
        raise OSError("disk full")
    monkeypatch.setattr(scheduler, "_save", fail)
    with pytest.raises(OSError):
        scheduler.tick(datetime(2026, 11, 2, 10, 0))
    assert not job.pending_delivery
    assert not scheduler.has_pending()


def test_handoff_preserves_durable_minute_deduplication(tmp_path):
    source = Scheduler(tmp_path)
    durable = source.schedule_job("* * * * *", "durable", durable=True)
    temporary = source.schedule_job("* * * * *", "temporary")
    now = datetime(2026, 11, 2, 10, 0)
    next_minute = now + timedelta(minutes=1)
    source.tick(now)
    delivered = source.consume_queue()
    assert {job.id for job in delivered} == {durable.id, temporary.id}
    source.acknowledge(delivered)

    source.pause_dispatch()
    source.tick(next_minute)
    assert not source.has_pending()
    successor = Scheduler(tmp_path)
    source.transfer_fired_markers(successor)
    successor.tick(now)
    assert not successor.has_pending()
    successor.tick(next_minute)
    assert [job.id for job in successor.consume_queue()] == [durable.id]

    # If target preparation aborts, the original scheduler can still fire the next minute.
    source.resume_dispatch()
    source.tick(next_minute)
    assert {job.id for job in source.consume_queue()} == {durable.id, temporary.id}
