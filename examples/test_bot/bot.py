"""
A Discord bot for trying ChimeraKit by hand. See README.md in this folder.

It uses a sandbox inside itself unless CHIMERA_MODE is live, so by default no real funds are involved.
"""
import os
import pathlib
from typing import Literal, Optional

import discord
from discord import app_commands
from dotenv import load_dotenv

from bank import Bank, Book, Refused, selftest
from chimerakit import AsyncChimera, ChimeraError
from chimerakit.client import RESOURCES
from chimerakit.sandbox import SANDBOX_SECRET, Sandbox

HERE = pathlib.Path(__file__).parent
LIVE_URL = "https://api.projectimagite.com"
Resource = Literal[RESOURCES]
Kind = Literal["deposit", "handoff", "withdrawal"]


class TestBot(discord.Client):
    def __init__(self, bank, live=False, allowed=(), guild_id=None):
        super().__init__(intents=discord.Intents.none(), allowed_mentions=discord.AllowedMentions.none())
        self.bank, self.live, self.allowed = bank, live, frozenset(allowed)
        self.guild = discord.Object(id=guild_id) if guild_id else None
        self.tree = app_commands.CommandTree(self)
        add_commands(self)

    async def setup_hook(self):
        if self.guild:                                     # commands in one server appear at once
            self.tree.copy_global_to(guild=self.guild)
            self.tree.clear_commands(guild=None)
        await self.tree.sync(guild=self.guild)

    async def on_ready(self):
        print("Signed in as %s, %s." % (self.user, "LIVE: real funds" if self.live else "sandbox: no real funds"), flush=True)
        print("Invite: %s" % discord.utils.oauth_url(self.application_id, scopes=("bot", "applications.commands")), flush=True)

    async def answer(self, interaction, call):
        """Runs one command and shows its text, or why it was refused, to the person who asked."""
        if self.allowed and interaction.user.id not in self.allowed:
            call.close()
            await interaction.response.send_message("You are not on this bot's tester list.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        try:
            text = await call
        except (Refused, ChimeraError, TypeError, ValueError) as e:
            text = "Refused: %s" % e
        await interaction.followup.send(("LIVE. " if self.live else "Sandbox. ") + text[:1900], ephemeral=True)


async def selftest_report():
    results = await selftest()
    lines = ["%s %s%s" % ("✅" if ok else "❌", name, "" if ok else ": " + detail) for name, ok, detail in results]
    return "%d of %d steps passed, in a private sandbox.\n%s" % (sum(ok for _, ok, _ in results), len(results), "\n".join(lines))


def add_commands(bot):
    tree, bank = bot.tree, bot.bank

    @tree.command(description="Run the whole journey in a private sandbox and report each step")
    async def selftest(interaction: discord.Interaction):
        await bot.answer(interaction, selftest_report())

    @tree.command(name="open", description="Open your account")
    async def open_(interaction: discord.Interaction, nation_id: app_commands.Range[int, 1]):
        await bot.answer(interaction, bank.open(interaction.user.id, nation_id))

    @tree.command(description="Show your balance, held funds and waiting deposits")
    async def balance(interaction: discord.Interaction):
        await bot.answer(interaction, bank.balance(interaction.user.id))

    @tree.command(description="Say funds are coming, and get the code for the note")
    async def deposit(interaction: discord.Interaction, resource: Resource, amount: str):
        await bot.answer(interaction, bank.deposit(interaction.user.id, resource, amount))

    @tree.command(description="One transfer shared between two clients")
    async def handoff(interaction: discord.Interaction, resource: Resource, first: discord.User, first_amount: str, second: discord.User, second_amount: str):
        await bot.answer(interaction, bank.handoff(interaction.user.id, resource, [(first.id, first_amount), (second.id, second_amount)]))

    @tree.command(description="Withdraw from your balance to an alliance")
    @app_commands.describe(alliance_id="Leave out to use the bank's registered alliance")
    async def withdraw(interaction: discord.Interaction, resource: Resource, amount: str, alliance_id: Optional[app_commands.Range[int, 1]] = None):
        await bot.answer(interaction, bank.withdraw(interaction.user.id, resource, amount, alliance_id))

    @tree.command(description="Check a deposit, handoff or withdrawal")
    async def status(interaction: discord.Interaction, kind: Kind, number: app_commands.Range[int, 1]):
        await bot.answer(interaction, bank.status(kind, number))

    @tree.command(description="Say a sent withdrawal reached the alliance")
    @app_commands.describe(code="The note on the transfer in the receiving alliance's bank record")
    async def confirm(interaction: discord.Interaction, number: app_commands.Range[int, 1], code: str):
        await bot.answer(interaction, bank.confirm(number, code))

    @tree.command(description="Repeat your requests that got no clear answer. It cannot act twice")
    async def retry(interaction: discord.Interaction):
        await bot.answer(interaction, bank.retry(interaction.user.id))

    if bot.live:
        return

    @tree.command(description="Sandbox: act out the in-game transfer for a code")
    async def arrive(interaction: discord.Interaction, code: str):
        await bot.answer(interaction, bank.arrive(code))

    @tree.command(description="Sandbox: act out Chimera sending a withdrawal")
    async def send(interaction: discord.Interaction, number: app_commands.Range[int, 1]):
        await bot.answer(interaction, bank.send(number))


def ids(text):
    return [int(x) for x in (text or "").replace(",", " ").split()]


def main():
    load_dotenv(HERE / ".env")
    token, mode = os.getenv("DISCORD_TOKEN"), (os.getenv("CHIMERA_MODE") or "sandbox").strip().lower()
    allowed, guild = ids(os.getenv("TESTER_IDS")), ids(os.getenv("DISCORD_SERVER_ID"))
    if mode not in ("sandbox", "live"):
        raise SystemExit("CHIMERA_MODE is sandbox or live.")
    if not token:
        raise SystemExit("Set DISCORD_TOKEN in %s. See README.md." % (HERE / ".env"))
    guild_id = guild[0] if guild else None
    if mode == "live":
        if not os.getenv("CHIMERA_SECRET") or not allowed:
            raise SystemExit("Live mode moves real funds, so it needs CHIMERA_SECRET and TESTER_IDS.")
        chimera = AsyncChimera(os.environ["CHIMERA_SECRET"], base_url=os.getenv("CHIMERA_URL") or LIVE_URL)
        TestBot(Bank(chimera, Book(str(HERE / "requests.db"))), True, allowed, guild_id).run(token)
        return
    with Sandbox() as box:
        TestBot(Bank(AsyncChimera(SANDBOX_SECRET, base_url=box.url), box=box), False, allowed, guild_id).run(token)


if __name__ == "__main__":
    main()
