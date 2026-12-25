"""
What the test bot does, with no Discord in it. Every method returns the text to show.

    python bank.py        runs the self-test on its own, with no Discord and no real funds
"""
import asyncio
import json
import sqlite3

from chimerakit import AsyncChimera, ChimeraError, Conflict, Line, Unavailable, new_request_id
from chimerakit.sandbox import SANDBOX_SECRET, Sandbox

CHIMERA_ALLIANCE = 15065


class Refused(Exception):
    """Something the bot itself will not do. The text is shown to the person."""


class Book:
    """Request IDs, saved BEFORE each call, so a crash or a timeout can repeat a call and never act twice."""

    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS requests (request_id TEXT PRIMARY KEY, who TEXT NOT NULL, kind TEXT NOT NULL, args TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'open')")

    def save(self, request_id, who, kind, args):
        with self.db:
            self.db.execute("INSERT INTO requests (request_id, who, kind, args) VALUES (?, ?, ?, ?)", (request_id, str(who), kind, json.dumps(args)))

    def close(self, request_id, state):
        with self.db:
            self.db.execute("UPDATE requests SET state = ? WHERE request_id = ?", (state, request_id))

    def unfinished(self, who):
        rows = self.db.execute("SELECT request_id, kind, args FROM requests WHERE who = ? AND state = 'open' ORDER BY rowid", (str(who),)).fetchall()
        return [(rid, kind, json.loads(args)) for rid, kind, args in rows]


def show(amounts):
    parts = ["$%s" % format(v, ",.2f") if k == "money" else "%s %s" % (format(v, ",.2f"), k) for k, v in amounts.items() if v]
    return ", ".join(parts) or "nothing"


class Bank:
    """`box` is the sandbox when there is one. Without it the bot is live, and the in-game steps are done by a person in the game."""

    def __init__(self, chimera, book=None, box=None):
        self.chimera, self.book, self.box = chimera, book or Book(), box

    async def _account(self, who):
        async for account in self.chimera.iter_accounts():
            if account.discord_id == int(who):
                return account
        raise Refused("There is no account for <@%s> yet. Use /open first." % who)

    # -- calls that create something ---------------------------------------
    async def _create(self, who, kind, args):
        request_id = new_request_id()
        self.book.save(request_id, who, kind, args)
        return await self._run(request_id, kind, args)

    async def _run(self, request_id, kind, args):
        try:
            made = await getattr(self, "_make_" + kind)(request_id, args)
        except Unavailable:
            raise Refused("Chimera gave no clear answer, so this may or may not have worked. Use /retry: it repeats the same request and cannot act twice.")
        except (ChimeraError, TypeError, ValueError):
            self.book.close(request_id, "refused")
            raise
        self.book.close(request_id, "done")
        return made

    async def _make_deposit(self, request_id, args):
        d = await self.chimera.create_deposit(args["discord_id"], args["nation_id"], args["amounts"], request_id=request_id)
        return "**Deposit #%d** for %s\n%s" % (d.deposit_id, show(d.amounts), self._how_to_send(d, "deposit", d.deposit_id))

    async def _make_handoff(self, request_id, args):
        h = await self.chimera.create_handoff([Line(**line) for line in args["lines"]], request_id=request_id)
        return "**Handoff #%d** for %d clients, %s in total\n%s" % (h.handoff_id, len(h.lines), show(h.amounts), self._how_to_send(h, "handoff", h.handoff_id))

    async def _make_withdrawal(self, request_id, args):
        w = await self.chimera.create_withdrawal(args["discord_id"], args["nation_id"], args["amounts"], request_id=request_id, alliance_id=args["alliance_id"])
        then = "Next: `/send %d` acts out Chimera sending it." % w.withdrawal_id if self.box else "Watch it with /status. When it is sent, find it in that alliance's bank record and use /confirm."
        return "**Withdrawal #%d** of %s to alliance %d. The funds are held.\n%s" % (w.withdrawal_id, show(w.amounts), w.alliance_id, then)

    def _how_to_send(self, made, kind, number):
        if self.box:
            return "Code: `%s`\nNext: `/arrive %s` acts out the in-game transfer." % (made.code, made.code)
        return ("In the game, send exactly that from alliance %d to Chimera (alliance %d), with this as the whole note:\n`%s`\nDo it before <t:%d:t>, then check it with `/status %s %d`."
                % (made.alliance_id, CHIMERA_ALLIANCE, made.code, made.expires_at.timestamp(), kind, number))

    # -- the commands --------------------------------------------------------
    async def open(self, who, nation_id):
        a = await self.chimera.open_account(who, nation_id)
        return "Account %d is open for <@%d>, nation %d." % (a.accountid, a.discord_id, a.nation_id)

    async def balance(self, who):
        a = await self._account(who)
        lines = ["Available: %s" % show(a.available)]
        if a.on_the_way:
            lines.append("Held for withdrawals: %s" % show(a.on_the_way))
        lines += ["Waiting for deposit or handoff #%d: %s" % (p.deposit_id, show(p.amounts)) for p in a.pending_deposits]
        return "\n".join(lines + (["This account is frozen."] if a.frozen else []))

    async def deposit(self, who, resource, amount):
        a = await self._account(who)
        return await self._create(who, "deposit", {"discord_id": str(who), "nation_id": a.nation_id, "amounts": {resource: amount}})

    async def handoff(self, who, resource, shares):
        """`shares` is a list of (discord_id, amount)."""
        lines = []
        for client, amount in shares:
            a = await self._account(client)
            lines.append({"discord_id": str(client), "nation_id": a.nation_id, "amounts": {resource: amount}})
        return await self._create(who, "handoff", {"lines": lines})

    async def withdraw(self, who, resource, amount, alliance_id=None):
        a = await self._account(who)
        return await self._create(who, "withdrawal", {"discord_id": str(who), "nation_id": a.nation_id, "amounts": {resource: amount}, "alliance_id": alliance_id})

    async def retry(self, who):
        waiting = self.book.unfinished(who)
        if not waiting:
            return "Nothing is waiting to be repeated."
        out = []
        for request_id, kind, args in waiting:
            try:
                out.append(await self._run(request_id, kind, args))
            except (Refused, ChimeraError) as e:
                out.append("The %s was not made: %s" % (kind, e))
        return "\n\n".join(out)

    async def status(self, kind, number):
        found = await {"deposit": self.chimera.get_deposit, "handoff": self.chimera.get_handoff, "withdrawal": self.chimera.get_withdrawal}[kind](number)
        return "%s #%d: **%s** (%s)" % (kind.capitalize(), number, found.status, show(found.amounts))

    async def confirm(self, number, code):
        await self.chimera.confirm_withdrawal(number, code.strip())
        return "Confirmed. " + await self.status("withdrawal", number)

    # -- acting out the game, in the sandbox only -----------------------------
    def _sandbox(self):
        if self.box is None:
            raise Refused("That works in the sandbox only. The bot is live, so this step happens in the game.")
        return self.box

    async def arrive(self, code):
        box, code = self._sandbox(), code.strip()
        wanted = next((r["amounts"] for r in list(box.requests.values()) if r["code"] == code and r["group"] == "deposit"), None)
        if wanted is None:
            raise Refused("No deposit or handoff has that code.")
        got = box.arrive(code, **wanted)
        return "The transfer arrived: **%s**%s" % (got["status"], ". " + got["reason"] if got["reason"] else "")

    async def send(self, number):
        box = self._sandbox()
        await self.chimera.get_withdrawal(number)              # raises NotFound for a number that isn't a withdrawal
        sent = box.send(number)
        return "Withdrawal #%d: **%s**. The note in the game is `%s`.\nNext: `/confirm %d %s`" % (number, sent["status"], sent["code"], number, sent["code"])


async def selftest():
    """The whole journey through this bot's own methods, in a sandbox of its own. Returns [(step, passed, detail)]."""
    results = []

    async def step(name, call, expect):
        try:
            text = await call
        except Exception as e:                    # the point is to report every failure, whatever it is
            text = "%s: %s" % (type(e).__name__, e)
        results.append((name, expect in text, text))

    with Sandbox() as box:
        async with AsyncChimera(SANDBOX_SECRET, base_url=box.url, pause=0) as chimera:
            bank, code = Bank(chimera, box=box), lambda: list(box.requests.values())[-1]["code"]
            await step("open the first account", bank.open(1001, 111), "is open")
            await step("open the second account", bank.open(1002, 222), "is open")
            await step("ask to deposit", bank.deposit(1001, "money", "1000.00"), "Deposit #1")
            await step("refuse a second open deposit", bank.deposit(1001, "money", "5"), "already has a deposit")
            await step("credit the deposit", bank.arrive(code()), "credited")
            await step("ask for a handoff", bank.handoff(1001, "money", [(1001, "250"), (1002, "750")]), "Handoff #2")
            await step("credit the handoff", bank.arrive(code()), "credited")
            await step("show the balance", bank.balance(1001), "Available: $1,250.00")
            await step("ask to withdraw", bank.withdraw(1001, "money", "400"), "Withdrawal #3")
            await step("hold the funds", bank.balance(1001), "Held for withdrawals: $400.00")
            await step("refuse to spend held funds", bank.withdraw(1001, "money", "900"), "does not hold enough")
            await step("refuse to confirm too early", bank.confirm(3, code()), "has not been sent")
            await step("send the withdrawal", bank.send(3), "sent")
            await step("confirm the withdrawal", bank.confirm(3, code()), "completed")
            await step("show the final balance", bank.balance(1001), "Available: $850.00")
    return results


if __name__ == "__main__":
    outcome = asyncio.run(selftest())
    for name, passed, detail in outcome:
        print("%s  %s%s" % ("pass" if passed else "FAIL", name, "" if passed else "  -> " + detail))
    raise SystemExit(0 if all(p for _, p, _ in outcome) else 1)
