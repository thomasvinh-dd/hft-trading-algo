"""Regression tests for the bot launcher / watchdog process patterns.

The bug
-------

``scripts/launch_momentum.sh`` killed the process with:

    pkill -9 -f "auto-trading-bot.*--strategy momentum"

``pkill -f`` matches the pattern as a REGEX against the whole command
line, and it is a SUBSET match - it does not need to consume the end of
the string. So the pattern also matched the signal-driven bot's command
line:

    ... --strategy momentum_signal   <- matched by "--strategy momentum"

Consequence: every time the replay launcher ran (by hand, or via the
*/5 watchdog), it killed the ``momentum_signal`` bot. The watchdog log
shows exactly that on 2026-12-01T02:00:02 - "momentum_signal bot down,
relaunching" - right after the replay bot was started.

The same subset-match bug was in the watchdog's own ``pgrep`` pattern:
``pgrep -f "[a]uto-trading-bot.*--strategy momentum"`` reports the
``momentum_signal`` bot as "the momentum bot is alive", so the watchdog
would NOT restart the replay bot if only the signal bot were running.

The fix anchors the pattern on the end of the argument:
``--strategy momentum( |$)``.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

CMD_MOMENTUM = (
    "python3 -u -m vietnam_algo.main auto-trading-bot --account-no 0003937868 "
    "--loan-package-id 1775 --sleep-seconds 60 --no-sync-data --strategy momentum"
)
CMD_MOMENTUM_SIGNAL = (
    "python3 -u -m vietnam_algo.main auto-trading-bot --account-no 0003937868 "
    "--loan-package-id 1775 --sleep-seconds 60 --no-sync-data --strategy momentum_signal"
)
CMD_AUTOFIN = (
    "python3 -u -m vietnam_algo.main auto-trading-bot --account-no 0003937868 "
    "--loan-package-id 1775 --sleep-seconds 60 --no-sync-data --strategy autofin_signal"
)


def _read(path: Path) -> str:
    if not path.exists():
        pytest.skip(f"{path.name} not present in this checkout")
    return path.read_text(encoding="utf-8")


def _launcher_patterns(script: str) -> list[str]:
    """Extract the process patterns from a launcher script.

    Only the ``pkill``/``pgrep`` command lines count - a pattern quoted
    in a comment is documentation, not behaviour.
    """
    text = _read(REPO_ROOT / script)
    patterns: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if "pkill" not in stripped and "pgrep" not in stripped:
            continue
        patterns.extend(re.findall(r'p(?:kill|grep)[^\n]*?-f\s+"([^"]+)"', stripped))
    return patterns


@pytest.mark.parametrize(
    "script",
    ["scripts/launch_momentum.sh", "scripts/launch_momentum_signal.sh"],
)
def test_launcher_kill_patterns_are_anchored(script: str) -> None:
    """Every ``pkill``/``pgrep`` strategy pattern must anchor the end.

    Without the anchor, ``--strategy momentum`` also matches
    ``--strategy momentum_signal``.
    """
    patterns = _launcher_patterns(script)
    assert patterns, f"no process pattern found in {script}"

    # The OTHER momentum bot's command line must not match.
    other = CMD_MOMENTUM_SIGNAL if "signal" not in script else CMD_MOMENTUM
    for raw in patterns:
        pattern = raw.replace("[a]", "a")
        compiled = re.compile(pattern)
        assert compiled.search(other) is None, (
            f"{script}: pattern {raw!r} also matches the other momentum bot"
        )


@pytest.mark.parametrize(
    "script",
    ["scripts/launch_momentum.sh", "scripts/launch_momentum_signal.sh"],
)
def test_each_launcher_kills_exactly_its_own_strategy(script: str) -> None:
    patterns = _launcher_patterns(script)
    assert patterns

    own = (
        CMD_MOMENTUM_SIGNAL
        if "signal" in script
        else CMD_MOMENTUM
    )
    other = CMD_MOMENTUM if "signal" in script else CMD_MOMENTUM_SIGNAL

    for raw in patterns:
        compiled = re.compile(raw.replace("[a]", "a"))
        assert compiled.search(own) is not None, (
            f"{script}: pattern {raw!r} does not match its own strategy"
        )
        assert compiled.search(other) is None, (
            f"{script}: pattern {raw!r} also matches the other momentum bot"
        )


def test_launcher_never_kills_the_autofin_bot() -> None:
    """The autofin bot is the LIVE one - a momentum launcher must not
    touch it.
    """
    for script in ("scripts/launch_momentum.sh", "scripts/launch_momentum_signal.sh"):
        for raw in _launcher_patterns(script):
            compiled = re.compile(raw.replace("[a]", "a"))
            assert compiled.search(CMD_AUTOFIN) is None, (
                f"{script}: pattern {raw!r} would kill the autofin bot"
            )


def _watchdog_patterns() -> list[str]:
    """Extract the watchdog's pgrep patterns.

    The watchdog is assembled into a single-quoted shell variable
    (``_watchdog='...'``) that contains several ``pgrep -f "..."``
    commands, so the patterns have to be read out of that variable
    rather than scanned as loose text.
    """
    text = _read(REPO_ROOT / "scripts/install_cron.sh")
    match = re.search(r"_watchdog='(.*?)'\s*$", text, re.MULTILINE | re.DOTALL)
    assert match, "no _watchdog shell variable found"
    return re.findall(r'pgrep -f "([^"]+)"', match.group(1))


def test_watchdog_patterns_are_anchored() -> None:
    """The watchdog in ``install_cron.sh`` must not confuse the two
    momentum bots with each other.

    ``pgrep -f`` matches the pattern as a REGEX SUBSET against the whole
    command line, so an unanchored ``--strategy momentum`` also matches
    ``--strategy momentum_signal``. The watchdog would then consider the
    replay bot alive when only the signal bot was running, and would
    never restart it.
    """
    patterns = _watchdog_patterns()
    assert patterns, "no watchdog pgrep pattern found"

    for raw in patterns:
        compiled = re.compile(raw.replace("[a]", "a"))
        if compiled.search(CMD_MOMENTUM) is not None:
            assert compiled.search(CMD_MOMENTUM_SIGNAL) is None, (
                f"watchdog pattern {raw!r} treats momentum_signal as the "
                "replay bot - the watchdog would not restart the replay bot"
            )
        if compiled.search(CMD_MOMENTUM_SIGNAL) is not None:
            assert compiled.search(CMD_MOMENTUM) is None, (
                f"watchdog pattern {raw!r} treats momentum as the "
                "signal bot"
            )


def _targets_strategy(pattern: str, strategy: str) -> bool:
    """Does this process pattern target exactly ``strategy``?

    The strategy name must be followed by a space or the end of the
    pattern, so ``--strategy momentum`` does not count as targeting
    ``momentum_signal``. The anchored form we use is
    ``--strategy momentum( |$)`` - the ``( |$)`` is a REGEX group, so
    we look for the name followed by ``(``, a space, or the end.
    """
    return re.search(
        rf"--strategy {re.escape(strategy)}(?:\(|\s|$)",
        pattern,
    ) is not None


def test_watchdog_knows_the_live_bots() -> None:
    """The watchdog must watch every bot that is supposed to stay up.

    As of 2026-12-01 the replay-driven ``momentum`` bot was removed from
    the watchdog: it re-runs a ~6.5-minute backtest every EOD and then
    replays only the rows whose date equals today, so it almost never
    has a signal while burning CPU. ``momentum_signal`` replaced it.

    The two bots the watchdog still owns are ``autofin_signal`` (the
    live one) and ``momentum_signal``.
    """
    patterns = _watchdog_patterns()
    for strategy, cmd in (
        ("autofin_signal", CMD_AUTOFIN),
        ("momentum_signal", CMD_MOMENTUM_SIGNAL),
    ):
        matching = [
            p for p in patterns
            if _targets_strategy(p, strategy)
        ]
        assert matching, f"watchdog does not watch {strategy}"

        # And it must match exactly that strategy's command line.
        compiled = re.compile(matching[0].replace("[a]", "a"))
        assert compiled.search(cmd) is not None, (
            f"watchdog pattern {matching[0]!r} does not match {strategy}'s command line"
        )


def test_watchdog_does_not_restart_the_replay_bot() -> None:
    """The replay-driven ``momentum`` bot must NOT be auto-restarted.

    It was removed on 2026-12-01 because it costs a ~6.5-minute
    backtest per EOD and almost never has a signal to trade.
    """
    patterns = _watchdog_patterns()
    replay = [
        p for p in patterns
        if _targets_strategy(p, "momentum")
    ]
    assert not replay, (
        "the watchdog still restarts the replay-driven momentum bot: "
        + "; ".join(replay)
    )


def test_watchdog_patterns_never_cross_match_the_two_momentum_bots() -> None:
    """No watchdog pattern may treat one momentum bot as the other."""
    patterns = _watchdog_patterns()
    for raw in patterns:
        compiled = re.compile(raw.replace("[a]", "a"))
        if compiled.search(CMD_MOMENTUM) is not None:
            assert compiled.search(CMD_MOMENTUM_SIGNAL) is None, (
                f"watchdog pattern {raw!r} matches both momentum bots"
            )
