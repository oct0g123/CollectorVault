# Vault — Collection Cataloger

A **local-first** collection manager for sports cards, Lego sets, and N-scale
trains. Everything lives in one portable SQLite file (`vault.db`) plus a
`photos/` directory — no cloud, no subscription, no lock-in. Back the whole
thing up by copying one folder (or run `vault backup`).

> **Status:** Session 1 complete — data model, migrations, and the CLI
> (`add` / `list` / `stats` / `backup` / `seed`). The web UI, charts, exports,
> and eBay/BrickLink valuation providers arrive in later sessions (see
> *Roadmap* below).

---

## Requirements

- **Python 3.11+** (the project brief targets 3.12+; it runs fine on 3.11).
- macOS or Linux. Windows should work but is untested.

## Install

```bash
git clone <your-repo-url> vault
cd vault
python -m venv .venv && source .venv/bin/activate
pip install -e .            # add ".[dev]" for the test suite

# Create the database schema (and vault.db + photos/ under VAULT_HOME):
alembic upgrade head
```

Verify it works:

```bash
vault version
vault seed          # load ~10 sample items per category (dev/demo only)
vault stats
```

## Where data lives

By default Vault reads and writes in the **current working directory**:
`./vault.db` and `./photos/`. To keep your collection somewhere stable
regardless of where you run the command, set `VAULT_HOME`:

```bash
export VAULT_HOME="$HOME/vault-data"
```

All commands (and Alembic migrations) honor `VAULT_HOME`. Copy
`.env.example` to `.env` to set it (and, later, API keys) persistently.

## CLI

```bash
vault add <category> <name> [options]   # category: sports_card | lego | train | other
vault list [--category --tag --status --sort name|value|gain|acquired]
vault stats [--include-wishlist]
vault backup [--out path.zip]
vault seed [--force]                    # sample data
vault serve                             # web UI (Session 2 — placeholder for now)
```

Quick capture (the target is < 60 seconds per item):

```bash
vault add sports_card "2024 Prizm CJ Stroud" --paid 45 --from ebay --tag football
vault add lego "Hogwarts Castle 71043" --paid 400 --from "LEGO Store"
vault add train "Kato SD70ACe Union Pacific" --paid 120 --from ebay
```

`add` options: `--paid` (price), `--from` (source), `--date YYYY-MM-DD`,
`--qty`, `--location`, `--desc`, `--status owned|sold|wishlist`,
`--query` (valuation search string), `--tag` (repeatable). A category detail
row is created automatically; fill in card/Lego/train specifics via the web
forms (Session 2).

## How value & gain are calculated

- Valuations are **append-only**: an item's *current value* is its most recent
  valuation. The full history will power the value-over-time charts.
- `stats` totals count **owned** items only. **Sold** items are excluded
  (their realized P/L is tracked separately in a later phase) and **wishlist**
  items are excluded unless you pass `--include-wishlist`.
- All money is stored and computed as `Decimal` (exact cents), never float.

## Backups

```bash
vault backup                       # → ./backups/vault-backup-<timestamp>.zip
vault backup --out ~/Desktop/vault.zip
```

The archive contains `vault.db` and everything under `photos/`. Because the
entire collection is just those files, copying `$VAULT_HOME` is an equally
valid backup.

## Database migrations

The schema **will** evolve, so migrations are wired in from day one via
Alembic.

```bash
alembic upgrade head                      # apply latest schema
alembic revision --autogenerate -m "..."  # after changing vault/models.py
alembic downgrade -1                       # roll back one revision
```

> Migrations resolve the database URL from `VAULT_HOME`, the same as the app.
> When you add a custom column type to `vault/models.py`, the migration
> template already imports `vault.models`, so generated migrations can
> reference it.

## Adding a new collection category

The model is built to extend. To add, say, **coins**:

1. Add `coin = "coin"` to the `Category` enum in `vault/models.py`.
2. Add a `CoinDetails` model (1:1 with `items`, `item_id` PK + FK) and the
   matching `relationship` + `cascade` on `Item`, mirroring `CardDetails`.
3. Teach `build_search_query()` in `vault/queries.py` how to build a default
   query for the new category, and `_attach_details()` in `vault/cli.py` to
   create the detail row on `add`.
4. Generate and apply a migration:
   `alembic revision --autogenerate -m "add coins" && alembic upgrade head`.
5. (Later) add a detail form in the web UI and, if desired, a valuation
   provider.

## Valuation providers (later sessions)

Pricing is the riskiest part of this project and is built defensively:

- **eBay sold data is not freely available** via API, so v1 will use the eBay
  **Browse API** (free developer account) to estimate value from *active*
  listings (trimmed median × a discount factor), clearly labeled `ebay_active`.
- The **manual** provider is always available and needs no keys: the item page
  deep-links to a pre-built eBay *sold listings* search so you can eyeball real
  comps and type the number in.
- **BrickLink** has a proper price-guide API and will be preferred for Lego.

Setup for the eBay App ID / Cert ID and BrickLink keys (placed in `.env`) will
be documented here when those providers land. See `.env.example` for the
variables.

## Development

```bash
pip install -e ".[dev]"
pytest
```

## Roadmap

| Session | Scope |
|--------:|-------|
| **1 ✅** | Repo scaffold, models, migrations, CLI (`add`/`list`/`stats`/`backup`), seed data |
| 2 | FastAPI endpoints + web UI: browse, item detail, add/edit forms, photo upload |
| 3 | Dashboard analytics + charts, manual valuations, CSV export |
| 4 | eBay Browse API provider, `revalue` batch flow, value-change report |
| 5 | Insurance PDF export, BrickLink provider, polish |
