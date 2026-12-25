# Changelog

## 0.3.0 (2026-12-25)

- `Deposit.send_to_alliance_id` and `Handoff.send_to_alliance_id`: the alliance to send the funds **to**, which is Chimera's (15065).
  `alliance_id` is unchanged: it is the alliance they must come **from**, your registered one. The sandbox returns it too.

## 0.2.0 (2026-12-25)

- `create_withdrawal(..., alliance_id=...)`: name the alliance Chimera sends a withdrawal to. Leave it out to use your
  registered alliance, as before. A retry with the same request ID must name the same alliance.
- `Account.on_the_way` and `Account.available`. Chimera now holds a withdrawal's amounts and takes them off the balance when the
  transfer is sent, so `balances` include funds already promised to a withdrawal. Show clients `available`.
- The sandbox holds withdrawals the same way, supports `alliance_id`, and has `own_alliance_only` for a bank that may only send to
  its registered alliance.
- The client's User-Agent carries the real version.
- `examples/test_bot`: a Discord bot for trying every call against the sandbox.
- The README names the right alliances for a deposit: from yours, to Chimera (15065). 0.1.1's had this wrong.
- MIT license, tests that run against the sandbox alone, and releases built and published from GitHub.

## 0.1.1

- A fuller README, with the live address, scopes and going live.
- The sandbox refuses a client's sixth open withdrawal, as the real API does.

## 0.1.0

- The first version: accounts, deposits, handoffs, withdrawals, balances, retries
  with request IDs, the error types, `AsyncChimera`, and the sandbox.
