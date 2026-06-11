"""Typer CLI for Vault.

Session 1 implements the capture/admin core: ``add``, ``list``, ``stats``,
``backup``, plus a ``serve`` placeholder for the web UI (Session 2). Quick
capture is the priority — ``vault add card "..." --paid 45 --from ebay`` should
take well under the 60-second target in the brief.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from . import __version__
from .config import get_settings
from .db import session_scope
from .models import (
    CardDetails,
    Category,
    Item,
    LegoDetails,
    Status,
    TrainDetails,
)
from .queries import build_search_query, compute_stats, get_or_create_tags

app = typer.Typer(
    add_completion=False,
    help="Vault — local-first collection cataloger.",
    no_args_is_help=True,
)
console = Console()


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _parse_decimal(value: Optional[str], field: str) -> Optional[Decimal]:
    if value is None:
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        raise typer.BadParameter(f"{field!r} must be a number, got {value!r}")


def _parse_date(value: Optional[str], field: str) -> Optional[date]:
    if value is None:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise typer.BadParameter(f"{field!r} must be YYYY-MM-DD, got {value!r}")


def _money(value: Optional[Decimal]) -> str:
    return f"${value:,.2f}" if value is not None else "—"


def _attach_details(item: Item) -> None:
    """Create the empty category-specific detail row for a new item, so the
    1:1 relationship always exists and can be filled in via edit forms later."""
    if item.category == Category.sports_card:
        item.card_details = CardDetails()
    elif item.category == Category.lego:
        item.lego_details = LegoDetails()
    elif item.category == Category.train:
        item.train_details = TrainDetails(scale="N")


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #

@app.command()
def add(
    category: Category = typer.Argument(..., help="Item category."),
    name: str = typer.Argument(..., help="Display name."),
    paid: Optional[str] = typer.Option(None, "--paid", help="Acquired price."),
    acquired_from: Optional[str] = typer.Option(
        None, "--from", help="Where acquired (eBay, LCS, Target...)."
    ),
    acquired_date: Optional[str] = typer.Option(
        None, "--date", help="Acquired date, YYYY-MM-DD."
    ),
    qty: int = typer.Option(1, "--qty", help="Quantity.", min=1),
    location: Optional[str] = typer.Option(None, "--location", help="Physical location."),
    description: Optional[str] = typer.Option(None, "--desc", help="Free-form notes."),
    status: Status = typer.Option(Status.owned.value, "--status", help="Item status."),
    query: Optional[str] = typer.Option(
        None, "--query", help="Valuation search query (auto-generated if omitted)."
    ),
    tag: list[str] = typer.Option(
        None, "--tag", help="Tag to attach (repeatable)."
    ),
) -> None:
    """Add an item. Example: vault add sports_card "2024 Prizm CJ Stroud" --paid 45 --from ebay"""
    with session_scope() as session:
        item = Item(
            category=category,
            name=name,
            description=description,
            status=status,
            location=location,
            quantity=qty,
            acquired_price=_parse_decimal(paid, "--paid"),
            acquired_from=acquired_from,
            acquired_date=_parse_date(acquired_date, "--date"),
        )
        _attach_details(item)
        if tag:
            item.tags = get_or_create_tags(session, tag)
        item.search_query = query or build_search_query(item)
        session.add(item)
        session.flush()  # assign id
        new_id = item.id
        console.print(
            f"[green]Added[/green] #{new_id} [bold]{name}[/bold] "
            f"([cyan]{category.value}[/cyan])  query: [dim]{item.search_query}[/dim]"
        )


@app.command(name="list")
def list_items(
    category: Optional[Category] = typer.Option(None, "--category"),
    tag: Optional[str] = typer.Option(None, "--tag"),
    status: Optional[Status] = typer.Option(None, "--status"),
    sort: str = typer.Option(
        "name", "--sort", help="Sort by: name, value, gain, acquired."
    ),
) -> None:
    """List items in a table, with optional filters."""
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload
    from .models import Tag

    with session_scope() as session:
        stmt = select(Item).options(selectinload(Item.valuations))
        if category:
            stmt = stmt.where(Item.category == category)
        if status:
            stmt = stmt.where(Item.status == status)
        if tag:
            stmt = stmt.join(Item.tags).where(Tag.name == tag)
        items = list(session.execute(stmt).scalars().unique().all())

        def gain(it: Item) -> Decimal:
            cv = it.current_value
            if cv is None or it.acquired_price is None:
                return Decimal("0")
            return cv - it.acquired_price

        sort_keys = {
            "name": lambda it: it.name.lower(),
            "value": lambda it: it.current_value or Decimal("0"),
            "gain": gain,
            "acquired": lambda it: it.acquired_date or date.min,
        }
        if sort not in sort_keys:
            raise typer.BadParameter(f"--sort must be one of {', '.join(sort_keys)}")
        reverse = sort in {"value", "gain", "acquired"}
        items.sort(key=sort_keys[sort], reverse=reverse)

        table = Table(title=f"Vault — {len(items)} item(s)")
        table.add_column("ID", justify="right", style="dim")
        table.add_column("Category", style="cyan")
        table.add_column("Name")
        table.add_column("Status")
        table.add_column("Paid", justify="right")
        table.add_column("Value", justify="right")
        table.add_column("Gain", justify="right")

        for it in items:
            cv = it.current_value
            g = gain(it)
            gain_style = "green" if g > 0 else ("red" if g < 0 else "dim")
            table.add_row(
                str(it.id),
                it.category.value,
                it.name,
                it.status.value,
                _money(it.acquired_price),
                _money(cv),
                f"[{gain_style}]{_money(g) if cv is not None else '—'}[/{gain_style}]",
            )
        console.print(table)


@app.command()
def stats(
    include_wishlist: bool = typer.Option(
        False, "--include-wishlist", help="Count wishlist items in totals."
    ),
) -> None:
    """Terminal summary: totals and P/L by category (owned items only)."""
    with session_scope() as session:
        s = compute_stats(session, include_wishlist=include_wishlist)

        table = Table(title="Collection by category")
        table.add_column("Category", style="cyan")
        table.add_column("Items", justify="right")
        table.add_column("Cost basis", justify="right")
        table.add_column("Current value", justify="right")
        table.add_column("Gain", justify="right")
        table.add_column("Gain %", justify="right")

        for cat in Category:
            cs = s.by_category.get(cat)
            if not cs or cs.count == 0:
                continue
            g = cs.gain
            style = "green" if g > 0 else ("red" if g < 0 else "dim")
            pct = f"{cs.gain_pct * 100:+.1f}%" if cs.gain_pct is not None else "—"
            table.add_row(
                cat.value,
                str(cs.count),
                _money(cs.cost_basis),
                _money(cs.current_value),
                f"[{style}]{_money(g)}[/{style}]",
                f"[{style}]{pct}[/{style}]",
            )
        console.print(table)

        g = s.total_gain
        style = "green" if g > 0 else ("red" if g < 0 else "dim")
        pct = f"{s.total_gain_pct * 100:+.1f}%" if s.total_gain_pct is not None else "—"
        console.print()
        console.print(
            f"[bold]Total[/bold]  {s.total_count} items   "
            f"cost {_money(s.total_cost)}   value {_money(s.total_value)}   "
            f"gain [{style}]{_money(g)} ({pct})[/{style}]"
        )
        if s.unvalued_count:
            console.print(
                f"[yellow]{s.unvalued_count} item(s) have no valuation yet "
                f"and contribute $0 to current value.[/yellow]"
            )


@app.command()
def revalue(
    all_items: bool = typer.Option(False, "--all", help="Revalue all owned items."),
    category: Optional[Category] = typer.Option(None, "--category", help="Limit to a category."),
    item: Optional[int] = typer.Option(None, "--item", help="Revalue a single item by ID."),
    provider: str = typer.Option("auto", "--provider", help="Provider: auto | ebay | bricklink."),
    include_wishlist: bool = typer.Option(False, "--include-wishlist"),
    threshold: float = typer.Option(0.15, "--threshold", help="Flag moves at/above this fraction."),
) -> None:
    """Refresh market values via a valuation provider (eBay active listings).

    Suitable for cron/launchd: `vault revalue --all`. Significant moves are
    flagged in the summary.
    """
    from .revalue import revalue_items, select_items
    from .valuation import get_provider

    if not (all_items or category or item):
        console.print("[yellow]Specify what to revalue: --all, --category X, or --item ID.[/yellow]")
        raise typer.Exit(code=1)

    try:
        prov = get_provider(provider)
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)

    if not getattr(prov, "configured", True):
        console.print(
            f"[red]The '{prov.name}' provider isn't configured.[/red] Add the "
            "relevant API keys to your .env (see README → API key setup), or enter "
            "values manually in the web UI."
        )
        raise typer.Exit(code=1)

    with session_scope() as session:
        items = select_items(
            session,
            all_items=all_items,
            category=category,
            item_id=item,
            include_wishlist=include_wishlist,
        )
        if not items:
            console.print("[yellow]No matching items to revalue.[/yellow]")
            return
        console.print(f"Revaluing {len(items)} item(s) via [cyan]{prov.name}[/cyan]…")
        report = revalue_items(session, prov, items, threshold=threshold)

    if report.changes:
        table = Table(title=f"Revalued {report.updated_count} item(s)")
        table.add_column("ID", justify="right", style="dim")
        table.add_column("Name")
        table.add_column("Old", justify="right")
        table.add_column("New", justify="right")
        table.add_column("Change", justify="right")
        table.add_column("n", justify="right")
        table.add_column("", justify="center")
        for c in report.changes:
            if c.pct_change is None:
                pct, style = "—", "dim"
            else:
                pct = f"{c.pct_change * 100:+.1f}%"
                style = "green" if c.pct_change > 0 else ("red" if c.pct_change < 0 else "dim")
            lowconf = "[yellow]⚠[/yellow]" if (c.sample_size or 0) < 5 else ""
            table.add_row(
                str(c.item_id), c.name, _money(c.old_value), _money(c.new_value),
                f"[{style}]{pct}[/{style}]", str(c.sample_size or "—"),
                ("🚩" if c.flagged else "") + lowconf,
            )
        console.print(table)

    console.print(
        f"\n[bold]Done.[/bold] {report.updated_count} updated, "
        f"{report.skipped_count} skipped, {len(report.flagged)} flagged "
        f"(±{threshold * 100:.0f}%+)."
    )
    if report.flagged:
        console.print("[bold]Significant moves:[/bold]")
        for c in report.flagged:
            pct = f"{c.pct_change * 100:+.1f}%"
            console.print(f"  🚩 {c.name}: {_money(c.old_value)} → {_money(c.new_value)} ({pct})")
    if report.skipped:
        console.print(f"[dim]{report.skipped_count} skipped (no comps / not priced).[/dim]")


@app.command()
def backup(
    out: Optional[str] = typer.Option(None, "--out", help="Output .zip path."),
) -> None:
    """Zip vault.db + photos/ into a single timestamped archive."""
    import zipfile
    from pathlib import Path

    settings = get_settings()
    if not settings.db_path.exists():
        console.print("[red]No vault.db found — nothing to back up.[/red]")
        raise typer.Exit(code=1)

    if out:
        out_path = Path(out).expanduser()
    else:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backups = settings.home / "backups"
        backups.mkdir(parents=True, exist_ok=True)
        out_path = backups / f"vault-backup-{stamp}.zip"

    count = 0
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(settings.db_path, arcname="vault.db")
        count += 1
        if settings.photos_dir.exists():
            for p in sorted(settings.photos_dir.rglob("*")):
                if p.is_file():
                    zf.write(p, arcname=str(p.relative_to(settings.home)))
                    count += 1
    console.print(f"[green]Backed up[/green] {count} file(s) → {out_path}")


@app.command()
def serve() -> None:
    """Start the local web UI on localhost."""
    settings = get_settings()
    if not settings.db_path.exists():
        console.print(
            "[yellow]No vault.db yet — run [bold]alembic upgrade head[/bold] "
            "first to create the schema.[/yellow]"
        )
        raise typer.Exit(code=1)
    try:
        from .server import run
    except ModuleNotFoundError:
        console.print(
            "[red]Web dependencies not installed.[/red] Run: "
            "[bold]pip install -e '.[web]'[/bold]"
        )
        raise typer.Exit(code=1)
    console.print(
        f"[green]Vault[/green] → http://127.0.0.1:{settings.port}  "
        f"(data: {settings.home})"
    )
    run()


export_app = typer.Typer(help="Export the inventory (CSV now; insurance PDF in Session 5).")
app.add_typer(export_app, name="export")


@export_app.command("csv")
def export_csv(
    out: Optional[str] = typer.Option(None, "--out", help="Output .csv path."),
) -> None:
    """Export the full inventory to CSV."""
    from pathlib import Path

    from .exports import inventory_csv

    with session_scope() as session:
        text = inventory_csv(session)

    if out:
        path = Path(out).expanduser()
        path.write_text(text, encoding="utf-8")
        rows = text.count("\n") - 1
        console.print(f"[green]Exported[/green] {rows} row(s) → {path}")
    else:
        # No --out: write to stdout so it can be piped.
        typer.echo(text, nl=False)


@export_app.command("insurance-pdf")
def export_insurance_pdf(
    out: Optional[str] = typer.Option(None, "--out", help="Output .pdf path."),
    include_wishlist: bool = typer.Option(False, "--include-wishlist"),
) -> None:
    """Export an insurance-ready PDF (summary + itemized rows with photos)."""
    from datetime import datetime
    from pathlib import Path

    from .pdf_export import inventory_pdf

    with session_scope() as session:
        data = inventory_pdf(session, include_wishlist=include_wishlist)

    if out:
        path = Path(out).expanduser()
    else:
        stamp = datetime.now().strftime("%Y%m%d")
        path = get_settings().home / f"vault-insurance-{stamp}.pdf"
    path.write_bytes(data)
    console.print(f"[green]Wrote[/green] insurance PDF → {path}")


@app.command()
def seed(
    force: bool = typer.Option(
        False, "--force", help="Seed even if the database already has items."
    ),
) -> None:
    """Populate the database with ~10 sample items per category."""
    from .seed import seed as run_seed

    try:
        added = run_seed(force=force)
    except SystemExit as exc:
        console.print(f"[yellow]{exc}[/yellow]")
        raise typer.Exit(code=1)
    console.print(f"[green]Seeded[/green] {added} items across 3 categories.")


@app.command()
def version() -> None:
    """Print the Vault version."""
    console.print(f"vault {__version__}")


if __name__ == "__main__":  # pragma: no cover
    app()
