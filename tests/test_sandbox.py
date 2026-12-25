"""The client against the sandbox: every call, the retry rules, the errors, and the async client. No network beyond this computer."""
import asyncio
from decimal import Decimal

import pytest

from chimerakit import AccessDenied, AsyncChimera, Chimera, Conflict, Line, LimitExceeded, NotFound, new_request_id
from chimerakit import __version__
from chimerakit.client import _account, _deposit, _headers
from chimerakit.sandbox import ALLIANCE_ID, SANDBOX_SECRET, Sandbox

ALICE = ("1100000000000000001", 111)
BOB = ("1100000000000000002", 222)


@pytest.fixture
def world():
    with Sandbox() as game, Chimera(SANDBOX_SECRET, base_url=game.url, pause=0) as chimera:
        chimera.open_account(*ALICE)
        chimera.open_account(*BOB)
        yield game, chimera


def fund(game, chimera, who, money="1000.00"):
    d = chimera.create_deposit(who[0], who[1], {"money": money})
    game.arrive(d.code, money=money)
    return d


def account(chimera, who):
    return next(a for a in chimera.iter_accounts() if str(a.discord_id) == who[0])


def balance(chimera, who, resource="money"):
    return account(chimera, who).balances[resource]


def test_opening_an_account_twice_is_harmless(world):
    game, chimera = world
    first = chimera.open_account(*ALICE)
    assert chimera.open_account(*ALICE).accountid == first.accountid


def test_a_deposit_is_credited_only_when_the_exact_transfer_arrives(world):
    game, chimera = world
    d = chimera.create_deposit(ALICE[0], ALICE[1], {"money": Decimal("1000.00")})
    assert d.alliance_id == ALLIANCE_ID and len(d.code) == 16
    assert d.send_to_alliance_id == chimera.get_deposit(d.deposit_id).send_to_alliance_id == 15065          # from yours, to Chimera's
    assert chimera.get_deposit(d.deposit_id).status == "waiting"
    game.arrive(d.code, money="1000.00")
    assert chimera.get_deposit(d.deposit_id).status == "credited"
    assert balance(chimera, ALICE) == Decimal("1000.00")


@pytest.mark.parametrize("mistake", [{"note": "deposit ABC"}, {"alliance_id": 999}, {"money": "999.99"}])
def test_a_wrong_note_sender_or_amount_is_held_not_credited(world, mistake):
    game, chimera = world
    d = chimera.create_deposit(ALICE[0], ALICE[1], {"money": "1000.00"})
    sent = dict({"money": "1000.00"}, **mistake)
    game.arrive(d.code, **sent)
    assert chimera.get_deposit(d.deposit_id).status == "under_review"
    assert balance(chimera, ALICE) == 0


def test_a_handoff_credits_every_line(world):
    game, chimera = world
    h = chimera.create_handoff([Line(ALICE[0], ALICE[1], {"money": "250.00"}), Line(BOB[0], BOB[1], {"money": "750.00", "steel": "10"})])
    assert h.alliance_id == ALLIANCE_ID and h.send_to_alliance_id == chimera.get_handoff(h.handoff_id).send_to_alliance_id == 15065
    game.arrive(h.code, money="1000.00", steel="10")
    assert chimera.get_handoff(h.handoff_id).status == "credited"
    assert balance(chimera, ALICE) == Decimal("250.00") and balance(chimera, BOB, "steel") == Decimal("10.00")


def test_a_withdrawal_is_held_then_sent_then_completes_on_confirmation(world):
    game, chimera = world
    fund(game, chimera, ALICE)
    w = chimera.create_withdrawal(ALICE[0], ALICE[1], {"money": "400.00"})
    held = account(chimera, ALICE)
    assert w.alliance_id == ALLIANCE_ID
    assert held.balances["money"] == Decimal("1000.00") and held.on_the_way == {"money": Decimal("400.00")} and held.available["money"] == Decimal("600.00")
    with pytest.raises(Conflict):
        chimera.create_withdrawal(ALICE[0], ALICE[1], {"money": "600.01"})         # held funds cannot be spent twice
    game.send(w.withdrawal_id)
    game.send(w.withdrawal_id)                                                     # acting it out twice takes the funds once
    after = account(chimera, ALICE)
    assert after.balances["money"] == after.available["money"] == Decimal("600.00") and after.on_the_way == {}
    assert chimera.get_withdrawal(w.withdrawal_id).status == "sent"
    chimera.confirm_withdrawal(w.withdrawal_id, w.code)
    assert chimera.get_withdrawal(w.withdrawal_id).status == "completed"


def test_a_withdrawal_can_name_its_alliance_and_a_retry_cannot_change_it(world):
    game, chimera = world
    fund(game, chimera, ALICE)
    rid = new_request_id()
    w = chimera.create_withdrawal(ALICE[0], ALICE[1], {"money": "100.00"}, request_id=rid, alliance_id=4242)
    assert w.alliance_id == 4242
    again = chimera.create_withdrawal(ALICE[0], ALICE[1], {"money": "100.00"}, request_id=rid, alliance_id=4242)
    assert again.repeat and again.withdrawal_id == w.withdrawal_id
    with pytest.raises(Conflict):
        chimera.create_withdrawal(ALICE[0], ALICE[1], {"money": "100.00"}, request_id=rid, alliance_id=4243)
    assert account(chimera, ALICE).available["money"] == Decimal("900.00"), "a retry held the funds twice"


def test_a_bank_limited_to_its_own_alliance_cannot_name_another(world):
    game, chimera = world
    fund(game, chimera, ALICE)
    game.own_alliance_only = True
    with pytest.raises(Conflict):
        chimera.create_withdrawal(ALICE[0], ALICE[1], {"money": "1.00"}, alliance_id=4242)
    assert chimera.create_withdrawal(ALICE[0], ALICE[1], {"money": "1.00"}, alliance_id=ALLIANCE_ID).alliance_id == ALLIANCE_ID


def test_a_sixth_open_withdrawal_is_refused_until_one_closes(world):
    game, chimera = world
    fund(game, chimera, ALICE)
    opened = [chimera.create_withdrawal(ALICE[0], ALICE[1], {"money": "1.00"}) for _ in range(5)]
    with pytest.raises(Conflict):
        chimera.create_withdrawal(ALICE[0], ALICE[1], {"money": "1.00"})
    game.send(opened[0].withdrawal_id)
    chimera.confirm_withdrawal(opened[0].withdrawal_id, opened[0].code)
    chimera.create_withdrawal(ALICE[0], ALICE[1], {"money": "1.00"})


def test_an_answer_without_on_the_way_still_reads():
    raw = {"accountid": "1", "discord_id": "2", "nation_id": 3, "custody": "chimera", "frozen": False, "balances": {"money": "5.00"}}
    a = _account(raw)
    assert a.on_the_way == {} and a.available == {"money": Decimal("5.00")}


def test_the_client_names_its_own_version():
    assert _headers("chim_x")["User-Agent"] == "chimerakit/" + __version__


def test_the_same_request_id_acts_once(world):
    game, chimera = world
    rid = new_request_id()
    a = chimera.create_deposit(ALICE[0], ALICE[1], {"money": "5.00"}, request_id=rid)
    b = chimera.create_deposit(ALICE[0], ALICE[1], {"money": "5.00"}, request_id=rid)
    assert a.deposit_id == b.deposit_id and b.repeat
    with pytest.raises(Conflict):
        chimera.create_deposit(ALICE[0], ALICE[1], {"money": "6.00"}, request_id=rid)


def test_refusals_raise_the_documented_errors(world):
    game, chimera = world
    with pytest.raises(Conflict):
        chimera.create_withdrawal(ALICE[0], ALICE[1], {"money": "1.00"})            # nothing to withdraw
    with pytest.raises(NotFound):
        chimera.get_withdrawal(999999)
    with Chimera("chim_wrong", base_url=game.url, pause=0) as stranger, pytest.raises(AccessDenied):
        stranger.get_deposit(1)


def test_limits_are_enforced(world):
    game, chimera = world
    game.transfer_limit = Decimal("10")
    with pytest.raises(LimitExceeded):
        chimera.create_deposit(ALICE[0], ALICE[1], {"money": "11.00"})


@pytest.mark.parametrize("bad", [{"money": 1.5}, {"money": "1.234"}, {"money": "0"}, {"gold": "1"}, {}])
def test_bad_amounts_never_leave_the_computer(world, bad):
    game, chimera = world
    with pytest.raises((TypeError, ValueError)):
        chimera.create_deposit(ALICE[0], ALICE[1], bad)


def test_the_secret_is_only_sent_over_https():
    with pytest.raises(ValueError):
        Chimera(SANDBOX_SECRET, base_url="http://example.com")


def test_the_async_client_does_the_same():
    async def journey(url):
        async with AsyncChimera(SANDBOX_SECRET, base_url=url, pause=0) as chimera:
            await chimera.open_account(*ALICE)
            d = await chimera.create_deposit(ALICE[0], ALICE[1], {"money": "10.00"})
            return d
    with Sandbox() as game:
        d = asyncio.run(journey(game.url))
        game.arrive(d.code, money="10.00")
        with Chimera(SANDBOX_SECRET, base_url=game.url) as chimera:
            assert chimera.get_deposit(d.deposit_id).status == "credited"


def test_an_answer_without_the_new_field_still_reads():
    old = {"deposit_id": 1, "accountid": "5", "discord_id": "9", "nation_id": 7, "alliance_id": 1000, "code": "A" * 16, "amounts": {"money": "1.00"}, "status": "waiting",
           "created_at": "2026-12-25T20:00:00+00:00", "expires_at": "2026-12-25T20:30:00+00:00", "repeat": False}
    assert _deposit(old).send_to_alliance_id is None
    assert _deposit(dict(old, send_to_alliance_id=15065)).send_to_alliance_id == 15065
