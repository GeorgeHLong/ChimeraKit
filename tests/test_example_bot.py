"""The example bot's own logic. Discord is not needed: bank.py does not import it."""
import asyncio
import pathlib
import sys

import pytest

from chimerakit import AsyncChimera, Unavailable
from chimerakit.sandbox import SANDBOX_SECRET, Sandbox

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "examples" / "test_bot"))
import bank as example  # noqa: E402


def test_the_whole_journey_passes():
    failed = [r for r in asyncio.run(example.selftest()) if not r[1]]
    assert not failed


def test_a_lost_answer_is_repeated_and_acts_once(tmp_path):
    async def journey(box):
        async with AsyncChimera(SANDBOX_SECRET, base_url=box.url, pause=0) as chimera:
            path, real = str(tmp_path / "book.db"), chimera.create_withdrawal
            bank = example.Bank(chimera, example.Book(path), box)
            await bank.open(1, 11)
            await bank.deposit(1, "money", "10")
            await bank.arrive(list(box.requests.values())[-1]["code"])

            async def lost(*args, **kwargs):
                await real(*args, **kwargs)
                raise Unavailable("no answer")
            chimera.create_withdrawal = lost
            with pytest.raises(example.Refused):
                await bank.withdraw(1, "money", "4")
            chimera.create_withdrawal = real

            again = example.Bank(chimera, example.Book(path), box)               # as after a restart
            assert "Withdrawal #2" in await again.retry(1)
            assert await again.retry(1) == "Nothing is waiting to be repeated."
            return await again.balance(1)
    with Sandbox() as box:
        text = asyncio.run(journey(box))
        assert "Available: $6.00" in text and "Held for withdrawals: $4.00" in text


def test_the_sandbox_steps_are_refused_when_live():
    for call in (example.Bank(None).arrive("X"), example.Bank(None).send(1)):
        with pytest.raises(example.Refused):
            asyncio.run(call)
