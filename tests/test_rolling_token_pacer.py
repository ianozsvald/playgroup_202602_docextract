"""
Author: Mani Sarkar
Created: 2026-12-20
Scope: Unit tests for utils.RollingTokenPacer: holds calls back so tokens in any
       rolling window stay under budget, using an injected fake clock.
"""


class _FakeClock:
    """Manual clock; sleep() advances time instead of blocking."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, secs: float) -> None:
        self.slept.append(secs)
        self.now += secs


def _pacer(budget: int, clock: _FakeClock):
    import utils

    return utils.RollingTokenPacer(
        budget=budget, window_secs=60.0, clock=clock.time, sleep=clock.sleep
    )


class TestRollingTokenPacerShould:
    """Verifies the rolling-window token budget."""

    def test_given_room_in_budget_when_paced_then_no_sleep(self) -> None:
        """
        Scenario: first call fits inside the budget
        Slice: google-tpm-pacing
        Given an empty pacer with budget 1000
        When pace is asked for 400 tokens
        Then it returns without sleeping
        """
        ### Given
        clock = _FakeClock()
        pacer = _pacer(1000, clock)

        ### When
        pacer.pace(400)

        ### Then
        assert clock.slept == []

    def test_given_window_full_when_paced_then_sleeps_until_oldest_expires(self) -> None:
        """
        Scenario: recorded usage fills the budget, next call must wait for it to age out
        Slice: google-tpm-pacing
        Given 900 tokens recorded at t=0 against budget 1000
        When pace is asked for 300 tokens
        Then it sleeps until the 60s window has passed
        """
        ### Given
        clock = _FakeClock()
        pacer = _pacer(1000, clock)
        pacer.record(900)

        ### When
        pacer.pace(300)

        ### Then
        assert clock.slept == [60.0]

    def test_given_old_usage_when_paced_then_expired_entries_no_longer_count(self) -> None:
        """
        Scenario: usage older than the window no longer counts against the budget
        Slice: google-tpm-pacing
        Given 900 tokens recorded 61 seconds ago against budget 1000
        When pace is asked for 300 tokens
        Then it returns without sleeping
        """
        ### Given
        clock = _FakeClock()
        pacer = _pacer(1000, clock)
        pacer.record(900)
        clock.now += 61.0

        ### When
        pacer.pace(300)

        ### Then
        assert clock.slept == []
