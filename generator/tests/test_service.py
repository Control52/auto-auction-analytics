import threading
from datetime import timedelta

import pytest

from auction_gen.repository.in_memory import InMemoryRepository
from auction_gen.retry import RetryError


def test_once_creates_catalog_and_commits_a_batch(make_service, at):
    service = make_service()
    service.run_once()
    assert len(service.repository.auctions) == 11
    assert len(service.repository.models) == 40
    assert len(service.repository.grades) == 11
    assert service.repository.lots
    assert service.repository.checkpoint().next_ts == at + timedelta(minutes=1)


def test_backfill_cannot_overshoot_and_resumes_without_duplicates(make_service, at):
    repo = InMemoryRepository()
    service = make_service(repo, now=at + timedelta(minutes=12, seconds=10), batch_size=100000)
    service.run_once()
    before = repo.lots
    assert max(lot.event_ts for lot in before) == at + timedelta(minutes=12)
    make_service(repo, now=at + timedelta(minutes=12, seconds=10)).run_once()
    assert repo.lots == before
    make_service(repo, now=at + timedelta(minutes=13)).run_once()
    assert len(repo.lots) > len(before)


def test_replay_after_insert_succeeded_but_checkpoint_failed(make_service, at):
    class BrokenCheckpoint(InMemoryRepository):
        broken = True

        def save_checkpoint(self, value):
            if self.broken and self._checkpoint is not None:
                raise OSError("checkpoint unavailable")
            super().save_checkpoint(value)

    repo = BrokenCheckpoint()
    with pytest.raises(RetryError):
        make_service(repo).run_once()
    before = repo.lots
    assert before and repo.checkpoint().next_ts == at
    repo.broken = False
    make_service(repo).run_once()
    assert repo.lots == before
    assert repo.checkpoint().next_ts == at + timedelta(minutes=1)


def test_uncertain_insert_retries_identical_batch(make_service):
    class UncertainInsert(InMemoryRepository):
        calls = 0

        def insert_lots(self, lots):
            super().insert_lots(lots)
            self.calls += 1
            if self.calls == 1:
                raise OSError("acknowledgement lost")

    repo = UncertainInsert()
    make_service(repo).run_once()
    assert repo.calls == 2
    assert len(repo.lots) == len({lot.lot_sale_id for lot in repo.lots})
    assert repo.checkpoint()


def test_batch_size_does_not_change_simulation(make_service, at):
    now = at + timedelta(minutes=20)
    large, small = InMemoryRepository(), InMemoryRepository()
    make_service(large, now=now, batch_size=100000).run_once()
    while small.checkpoint() is None or small.checkpoint().next_ts <= now:
        make_service(small, now=now, batch_size=1).run_once()
    assert large.lots == small.lots


def test_live_batch_size_is_read_between_batches(make_service, at):
    stop = threading.Event()
    repo = InMemoryRepository()
    service = make_service(repo, now=at + timedelta(minutes=20), batch_size=1, stop=stop)
    sizes = []
    save = repo.save_checkpoint

    def commit(value):
        if not repo.lots:
            save(value)
            return
        sizes.append(len(repo.lots))
        save(value)
        if len(sizes) == 1:
            service.status.set_batch_size(100000)
        else:
            stop.set()

    repo.save_checkpoint = commit
    service.run()
    assert len(sizes) == 2
    assert max(lot.event_ts for lot in repo.lots) == at + timedelta(minutes=20)
    assert service.status.as_dict()["mode"] == "stopped"


def test_generation_changes_require_a_new_database(make_service):
    repo = InMemoryRepository()
    make_service(repo).run_once()
    with pytest.raises(ValueError, match="parameters changed"):
        make_service(repo, seed=43).run_once()


def test_future_start_and_stop_do_not_insert(make_service, at):
    service = make_service(now=at - timedelta(minutes=1))
    service.run_once()
    assert not service.repository.lots
    stop = threading.Event()
    stop.set()
    service = make_service(stop=stop)
    service.run()
    assert not service.repository.lots
