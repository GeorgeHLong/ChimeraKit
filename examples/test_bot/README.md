# Test bot

A small Discord bot for trying ChimeraKit by hand. By default it runs a sandbox inside itself: no Chimera secret, no real funds, and everything is forgotten when it stops.

## Set up

From the top of the repository:

```
pip install -e . -r examples/test_bot/requirements.txt
python examples/test_bot/bank.py
```

The second line runs the self-test without Discord. Then, for the bot:

1. Create an application at https://discord.com/developers/applications and copy its token from the **Bot** page. It needs no privileged intents.
2. Copy `.env.example` to `.env`, and fill in `DISCORD_TOKEN` and `DISCORD_SERVER_ID`.
3. Invite it: on the **OAuth2** page, make a URL with the scopes `bot` and `applications.commands`. It needs no permissions.
4. Run `python examples/test_bot/bot.py`.

## Try it

`/selftest` runs every step by itself. By hand:

1. `/open` with any nation ID, then `/deposit` money 1000
2. `/arrive` with the code, which acts out the in-game transfer, then `/balance`
3. `/withdraw` money 400, then `/balance` to see it held
4. `/send`, which acts out Chimera sending it, then `/confirm` with the code

There are also `/handoff`, `/status` and `/retry`. Only you see the bot's replies.

## Live mode

**This moves real funds.** Set `CHIMERA_MODE=live`, `CHIMERA_SECRET` and `TESTER_IDS`. The bot does not send anything in the game: it tells you what to send, and you do it. `/arrive` and `/send` are not there.

A tester can open an account for any nation ID they type, and can name any alliance on a withdrawal, so list only people you trust. Request IDs are kept in `requests.db`, so `/retry` still works after a restart.
