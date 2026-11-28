import hashlib
import hmac
import json
import os
import uuid
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import httpx
import typer
from rich.console import Console
from rich.table import Table

from annexa_scanner.cyclonedx import dumps, to_cyclonedx
from annexa_scanner.scanner import scan_project

app = typer.Typer(
    help="Find AI SDKs and models in Python, JavaScript, TypeScript and notebooks.",
    no_args_is_help=True,
)
console = Console(stderr=True)


class OutputFormat(StrEnum):
    TABLE = "table"
    JSON = "json"
    CYCLONEDX = "cyclonedx"


def _validate_dir(path: Path) -> Path:
    if not path.is_dir():
        console.print(f"[red]'{path}' is not a directory.[/red]")
        raise typer.Exit(code=2)
    return path


@app.command(help="Scan a directory and print a table or a CycloneDX 1.6 AI-BOM.")
def scan(
    path: Annotated[Path, typer.Argument(help="Directory to scan")],
    output_format: Annotated[OutputFormat, typer.Option("--format", "-f")] = OutputFormat.TABLE,
    output: Annotated[Path | None, typer.Option("--output", "-o", help="Write to a file")] = None,
    fail_on_findings: Annotated[
        bool, typer.Option(help="Exit 1 when AI components are found")
    ] = False,
) -> None:
    result = scan_project(_validate_dir(path))
    if output_format in (OutputFormat.JSON, OutputFormat.CYCLONEDX):
        rendered = dumps(result)
        if output:
            output.write_text(rendered + "\n", encoding="utf-8")
            console.print(f"Wrote {len(result.components)} components to {output}")
        else:
            typer.echo(rendered)
    else:
        table = Table(title=f"AI components in {result.root.name}")
        table.add_column("Component", style="cyan", no_wrap=True)
        table.add_column("Ecosystem")
        table.add_column("Version")
        table.add_column("Category", style="green")
        table.add_column("First seen")
        for c in result.components:
            first = f"{c.locations[0].path}:{c.locations[0].line}" if c.locations else "-"
            table.add_row(c.name, c.ecosystem, c.version or "unpinned", c.category, first)
        Console().print(table)
        console.print(f"{result.files_scanned} files scanned, {result.files_skipped} skipped.")
    if fail_on_findings and result.components:
        raise typer.Exit(code=1)


@app.command(help="Scan and send the AI-BOM to Annexa from CI.")
def report(
    path: Annotated[Path, typer.Argument(help="Directory to scan")],
    url: Annotated[str, typer.Option(envvar="ANNEXA_WEBHOOK_URL", help="Full webhook URL")],
    repository: Annotated[str, typer.Option(envvar="GITHUB_REPOSITORY")],
    head_sha: Annotated[str, typer.Option(envvar="GITHUB_SHA")],
    event: Annotated[str, typer.Option(help="pull_request or push")] = "push",
    pr_number: Annotated[int | None, typer.Option()] = None,
) -> None:
    secret = os.environ.get("ANNEXA_WEBHOOK_SECRET")
    if not secret:
        console.print("[red]Set ANNEXA_WEBHOOK_SECRET.[/red]")
        raise typer.Exit(code=2)
    result = scan_project(_validate_dir(path))
    body = json.dumps(
        {
            "event": event,
            "repository": repository,
            "head_sha": head_sha,
            "pr_number": pr_number,
            "ai_bom": to_cyclonedx(result),
        }
    ).encode()
    signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    response = httpx.post(
        url,
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Annexa-Signature-256": signature,
            "X-Annexa-Delivery": str(uuid.uuid4()),
        },
        timeout=30,
    )
    if response.status_code >= 400:
        console.print(
            f"[red]Annexa rejected the report ({response.status_code}): {response.text}[/red]"
        )
        raise typer.Exit(code=1)
    data = response.json()
    console.print(
        f"Drift: {data['has_drift']} (+{data['added']} -{data['removed']} ~{data['changed']}); "
        f"stale systems: {', '.join(data['stale_systems']) or 'none'}"
    )


if __name__ == "__main__":
    app()
