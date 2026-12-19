# Tool hire desk

The back office of a small shop that hires out tools: the price list, the booking diary, prices, late fees and the quotes staff read out over the phone.

All code is in `backend/`, in Python 3.12 with the standard library only.

| Module of `backend/src/toolhire/` | What it holds |
|---|---|
| `catalogue.py` | The price list, read from a CSV file: each tool's code, name, day rate, week rate and deposit. |
| `bookings.py` | The diary: who has which tool on which days, and no tool out twice on one day. |
| `pricing.py` | What a hire costs. |
| `returns.py` | Late fees, and how much of the deposit goes back. |
| `quotes.py` | The quote as text. |
| `money.py` | Amounts of money, always whole cents. |

## Run the tests

```
cd backend
uv run pytest
```

## Change something

Nothing is pushed to `main`.
Every change is a Blamingo task and comes in by a pull request whose check named `Blamingo` passes.
`AGENTS.md` says how; a person working with Claude Code only gives it the ticket and answers the questions Blamingo asks.
