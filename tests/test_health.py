"""health check לבוט: "חי" = טלגרם ענה לאחרונה, ולא רק שהתהליך קיים. בלי רשת."""
import asyncio

import pytest
from telegram.request import HTTPXRequest

import bot.main as bot
from core import health


@pytest.fixture(autouse=True)
def heartbeat(tmp_path, monkeypatch):
    path = tmp_path / ".heartbeat"
    monkeypatch.setattr(health, "HEARTBEAT", path)
    return path


def test_no_heartbeat_is_not_alive():
    assert not health.is_alive()


def test_alive_until_the_heartbeat_is_old():
    health.beat(now=1000)
    assert health.is_alive(now=1000 + health.STALE_AFTER - 1)
    assert not health.is_alive(now=1000 + health.STALE_AFTER + 1)


def test_broken_heartbeat_file_is_not_alive(heartbeat):
    heartbeat.write_text("", encoding="utf-8")
    assert not health.is_alive()


def test_disk_problem_does_not_break_the_bot(monkeypatch, tmp_path):
    monkeypatch.setattr(health, "HEARTBEAT", tmp_path / "missing" / ".heartbeat")
    health.beat()       # לא זורק
    assert not health.is_alive()


@pytest.mark.parametrize("status, alive", [(200, True), (409, False), (502, False)])
def test_only_a_good_answer_from_telegram_counts(monkeypatch, status, alive):
    """409 = עותק שני של הבוט רץ עם אותו טוקן. התהליך חי, אבל לא מקבל הודעות"""
    async def answer(self, *args, **kwargs):
        return status, b"{}"
    monkeypatch.setattr(HTTPXRequest, "do_request", answer)
    asyncio.run(bot.PollingRequest().do_request("url", "POST"))
    assert health.is_alive() is alive


def run_guard(ages):
    """מריץ את השומר על רשימת גילאים, ומחזיר אחרי כמה בדיקות הוא יצא (None = לא יצא)"""
    checks = iter(ages)
    exits = []

    class Done(Exception):
        pass

    def age():
        try:
            return next(checks)
        except StopIteration:
            raise Done from None

    def leave(code):
        exits.append(code)
        raise Done

    seen = []
    with pytest.raises(Done):
        health.guard(age=lambda: seen.append(1) or age(), sleep=lambda _: None, leave=leave)
    return (len(seen), exits[0]) if exits else None


def test_guard_exits_when_telegram_is_gone():
    late = health.EXIT_AFTER + 1
    assert run_guard([10, late, late, late]) == (3, 1)     # קוד יציאה 1: Docker מפעיל מחדש


def test_one_late_check_is_not_enough():
    """מחשב שהתעורר משינה: בדיקה אחת מאחרת, ומיד אחריה טלגרם עונה"""
    assert run_guard([10, health.EXIT_AFTER + 1, 5, 10]) is None


def test_stop_removes_the_heartbeat(heartbeat):
    health.beat()
    health.stop()
    assert not heartbeat.exists()
