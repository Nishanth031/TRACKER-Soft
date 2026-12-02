"""The worker notices that its parent is gone, by two independent signals."""

from __future__ import annotations

from focus_tracker.worker.parent import ParentWatch


def test_a_watch_is_alive_while_the_parent_id_is_unchanged() -> None:
    watch = ParentWatch(getppid=lambda: 42, process_alive=lambda: True)
    assert watch.alive()


def test_a_changed_parent_id_means_the_parent_is_gone() -> None:
    ids = iter([42, 1, 1])
    watch = ParentWatch(getppid=lambda: next(ids), process_alive=lambda: True)
    assert not watch.alive()


def test_a_dead_parent_process_means_the_parent_is_gone_even_if_the_id_is_unchanged() -> None:
    watch = ParentWatch(getppid=lambda: 42, process_alive=lambda: False)
    assert not watch.alive()


def test_the_real_watch_of_the_running_parent_is_alive() -> None:
    assert ParentWatch().alive()
