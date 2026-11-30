import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated

import httpx
import typer
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from annexa.assessment.application.keyword_classifier import KeywordClassifier
from annexa.compliance.infrastructure.c2pa_signer import make_test_certificate
from annexa.config.settings import normalise_database_url
from annexa.documents.infrastructure.audit_pack import verify_pack
from annexa.entrypoints.demo_seed import (
    AUDITOR_EMAIL,
    DEMO_TENANT,
    ENGINEER_EMAIL,
    OFFICER_EMAIL,
    OWNER_EMAIL,
    DemoSeedResult,
    reset_demo,
    seed_demo,
)
from annexa.entrypoints.di import Container
from annexa.entrypoints.http.app import create_app
from annexa.evals.runner import (
    KEYWORD_BASELINE_MIN_ACCURACY,
    EvalReport,
    default_dataset,
    format_report,
    run_classification_eval,
)
from annexa.regulation.infrastructure.eurlex import (
    DEFAULT_SOURCES,
    ActDownloadError,
    download_act,
    parse_act,
)
from annexa.shared.infrastructure.signing import key_id_for

app = typer.Typer(help="Annexa administration commands.", no_args_is_help=True)

MANUAL_DOWNLOAD_HINT = (
    "Open https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32024R1689 in a browser, "
    "save the page as HTML, then run: annexa-admin ingest-act --source /path/to/act.html "
    "(with Docker: docker compose cp act.html api:/tmp/act.html, then --source /tmp/act.html)."
)


def _run[T](work: Callable[[Container], Awaitable[T]]) -> T:
    async def main() -> T:
        container = Container()
        try:
            return await work(container)
        finally:
            await container.aclose()

    return asyncio.run(main())


@app.command(help="Create an organisation and its first owner account.")
def bootstrap(
    tenant: Annotated[str, typer.Option(help="Organisation name")],
    email: Annotated[str, typer.Option(help="Owner e-mail address")],
    password: Annotated[str, typer.Option(prompt=True, hide_input=True, confirmation_prompt=True)],
) -> None:
    result = _run(
        lambda c: c.identity.bootstrap(
            tenant_name=tenant, owner_email=email, owner_password=password
        )
    )
    typer.echo(f"Tenant id:       {result.tenant.id}")
    typer.echo(f"Owner user id:   {result.owner.id}")
    typer.echo(f"CI webhook path: /webhooks/ci/{result.tenant.id}")
    typer.echo(f"CI webhook secret (shown once): {result.webhook_secret}")


@app.command("db-init", help="Create the pgvector extension and the restricted application role.")
def db_init(
    app_password: Annotated[
        str, typer.Option(envvar="APP_DB_PASSWORD", help="Password for annexa_app")
    ],
    owner_url: Annotated[
        str, typer.Option(envvar="MIGRATION_DATABASE_URL", help="Owner connection URL")
    ],
    role: Annotated[str, typer.Option(help="Application role name")] = "annexa_app",
) -> None:
    if not role.replace("_", "").isalnum():
        typer.echo("Role names may only contain letters, digits and underscores.", err=True)
        raise typer.Exit(code=2)

    async def work() -> list[str]:
        engine = create_async_engine(normalise_database_url(owner_url))
        done: list[str] = []
        try:
            async with engine.begin() as conn:
                installed = await conn.scalar(
                    text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
                )
                if not installed:
                    await conn.execute(text("CREATE EXTENSION vector"))
                done.append("vector extension")
                exists = await conn.scalar(
                    text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": role}
                )
                literal = await conn.scalar(text("SELECT quote_literal(:p)"), {"p": app_password})
                if exists:
                    await conn.execute(text(f"ALTER ROLE {role} LOGIN PASSWORD {literal}"))
                    flags = (
                        await conn.execute(
                            text(
                                "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = :role"
                            ),
                            {"role": role},
                        )
                    ).one()
                    if flags.rolsuper or flags.rolbypassrls:
                        raise RuntimeError(
                            f"Role {role} is a superuser or bypasses row-level security. "
                            "Drop it or choose another role name."
                        )
                else:
                    await conn.execute(
                        text(f"CREATE ROLE {role} LOGIN PASSWORD {literal} NOSUPERUSER NOBYPASSRLS")
                    )
                done.append(f"role {role} {'updated' if exists else 'created'}")
                database = await conn.scalar(text("SELECT current_database()"))
                quoted = await conn.scalar(text("SELECT quote_ident(:d)"), {"d": database})
                await conn.execute(text(f"GRANT CONNECT ON DATABASE {quoted} TO {role}"))
                await conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {role}"))
                done.append("grants")
        finally:
            await engine.dispose()
        return done

    try:
        steps = asyncio.run(work())
    except RuntimeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    for step in steps:
        typer.echo(f"ok  {step}")


@app.command("seed-demo", help="Create a demo organisation with sample systems and evidence.")
def seed_demo_command(
    password: Annotated[
        str | None, typer.Option(help="Password for the demo accounts. Random if omitted.")
    ] = None,
) -> None:
    _print_demo(_run(lambda c: seed_demo(c, password)))


@app.command("reset-demo", help="Delete the demo organisation and create it again.")
def reset_demo_command(
    password: Annotated[
        str | None, typer.Option(help="Password for the demo accounts. Random if omitted.")
    ] = None,
) -> None:
    _print_demo(_run(lambda c: reset_demo(c, password)))


def _print_demo(result: DemoSeedResult) -> None:
    typer.echo(f"Organisation:  {DEMO_TENANT} ({result.tenant_id})")
    typer.echo(f"Systems:       {result.systems}")
    typer.echo(
        f"Sign in at /console as {OWNER_EMAIL}, {OFFICER_EMAIL}, {ENGINEER_EMAIL} "
        f"or {AUDITOR_EMAIL}"
    )
    typer.echo(f"Password:      {result.password}")


@app.command("ingest-act", help="Load the AI Act text, embed it and store it.")
def ingest_act(
    source: Annotated[
        str | None,
        typer.Option(help="Path or https URL of the Act as EUR-Lex HTML or plain text"),
    ] = None,
) -> None:
    if source is None or source.startswith("https://"):
        try:
            fetched = download_act((source,) if source else DEFAULT_SOURCES)
        except ActDownloadError as exc:
            typer.echo("Could not download the AI Act:", err=True)
            for attempt in exc.attempts:
                typer.echo(f"  {attempt}", err=True)
            typer.echo(MANUAL_DOWNLOAD_HINT, err=True)
            raise typer.Exit(code=1) from exc
        sections, origin = fetched.sections, fetched.source
    else:
        path = Path(source)
        if not path.is_file():
            typer.echo(f"{source} is not a file.", err=True)
            raise typer.Exit(code=2)
        sections, origin = parse_act(path.read_text(encoding="utf-8")), source
        if not sections:
            typer.echo(f"No articles found in {source}.", err=True)
            typer.echo(MANUAL_DOWNLOAD_HINT, err=True)
            raise typer.Exit(code=1)
    typer.echo(f"Parsed {len(sections)} articles and annexes from {origin}.")
    report = _run(lambda c: c.regulation.ingest(sections))
    typer.echo(f"Stored {report.chunks} chunks for regulation {report.version}.")


@app.command("eval", help="Run the classification eval. Exits 1 below the threshold.")
def run_eval(
    dataset: Annotated[
        Path | None, typer.Option(help="Dataset YAML. Defaults to the 60-case regression set.")
    ] = None,
    use_llm: Annotated[bool, typer.Option("--llm", help="Use the configured LLM")] = False,
    min_accuracy: Annotated[float, typer.Option(min=0, max=1)] = KEYWORD_BASELINE_MIN_ACCURACY,
) -> None:
    try:
        path = dataset or default_dataset()
    except FileNotFoundError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc
    if not path.is_file():
        typer.echo(f"{path} is not a file.", err=True)
        raise typer.Exit(code=2)

    async def work() -> EvalReport:
        if not use_llm:
            return await run_classification_eval(KeywordClassifier(), path, min_accuracy)
        container = Container()
        try:
            return await run_classification_eval(container.classifier, path, min_accuracy)
        finally:
            await container.aclose()

    report = asyncio.run(work())
    typer.echo(format_report(report, "LLM classifier" if use_llm else "Keyword classifier"))
    if not report.passed:
        raise typer.Exit(code=1)


@app.command(help="Check the database, Redis, language model and embeddings live.")
def doctor() -> None:
    async def work(container: Container) -> list[tuple[str, bool, str]]:
        results: list[tuple[str, bool, str]] = []

        async def check(name: str, probe: Callable[[], Awaitable[str]]) -> None:
            try:
                results.append((name, True, await probe()))
            except Exception as exc:
                results.append((name, False, f"{type(exc).__name__}: {exc}"[:200]))

        async def database() -> str:
            async with container.database.engine.connect() as conn:
                version = (await conn.execute(text("SHOW server_version"))).scalar_one()
                head = (
                    await conn.execute(text("SELECT version_num FROM alembic_version"))
                ).scalar_one()
            return f"PostgreSQL {version}, migration {head}"

        async def redis() -> str:
            await container.redis.ping()
            return "ping ok"

        async def llm() -> str:
            reply = await container.models.llm.generate_text("Reply with the single word OK.")
            return f"{container.models.llm.name}: {reply.strip()[:40]!r}"

        async def embeddings() -> str:
            vector = await container.models.embeddings.embed_query("Article 50 transparency")
            return f"{len(vector)} dimensions"

        async def regulation() -> str:
            async with container.uow(bypass=True) as uow:
                count = await uow.chunks.count(container.settings.regulation_version)
            if count == 0:
                raise LookupError("nothing ingested yet, run annexa-admin ingest-act")
            return f"{count} chunks ingested"

        await check("database", database)
        await check("redis", redis)
        await check("language model", llm)
        await check("embeddings", embeddings)
        await check("regulation text", regulation)
        results.append(("rule pack", True, container.rulepack.version))
        return results

    results = _run(work)
    for name, ok, detail in results:
        typer.echo(f"{'ok  ' if ok else 'FAIL'}  {name:<16} {detail}")
    if not all(ok for _, ok, _ in results):
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()


@app.command("openapi", help="Write the HTTP API's OpenAPI document as JSON.")
def openapi(
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="File to write. Prints to stdout if omitted."),
    ] = None,
) -> None:
    async def work(container: Container) -> str:
        return json.dumps(create_app(lambda: container).openapi(), indent=2)

    document = _run(work)
    if output is None:
        typer.echo(document)
    else:
        output.write_text(document + "\n", encoding="utf-8")
        typer.echo(f"Wrote {output}")


@app.command(
    "c2pa-test-certificate",
    help="Create a test certificate chain for C2PA content credentials. Not trusted by viewers.",
)
def c2pa_test_certificate(
    organisation: Annotated[str, typer.Option("--organisation", "-o")],
    directory: Annotated[Path, typer.Option("--directory", "-d")] = Path("."),
) -> None:
    chain, key = make_test_certificate(organisation)
    directory.mkdir(parents=True, exist_ok=True)
    cert_path, key_path = directory / "c2pa-chain.pem", directory / "c2pa-key.pem"
    cert_path.write_bytes(chain)
    key_path.write_bytes(key)
    key_path.chmod(0o600)
    typer.echo(f"Wrote {cert_path} and {key_path}")
    typer.echo(f"C2PA_SIGNING_CERT={cert_path.resolve()}")
    typer.echo(f"C2PA_SIGNING_KEY={key_path.resolve()}")
    typer.echo(
        "Use this only for testing: viewers will report the signer as untrusted. For production, "
        "use a certificate from a certification authority on the C2PA trust list."
    )


def _published_key(server: str) -> dict[str, str]:
    url = f"{server.rstrip('/')}/.well-known/annexa-ledger-key"
    response = httpx.get(url, timeout=15.0, follow_redirects=True)
    response.raise_for_status()
    body = response.json()
    return {str(body["key_id"]): str(body["public_key"])}


@app.command(
    "verify-pack",
    help="Check an audit pack: file digests, the manifest signature and the evidence chain.",
)
def verify_pack_command(
    pack: Annotated[Path, typer.Argument(exists=True, dir_okay=False, readable=True)],
    server: Annotated[
        str | None,
        typer.Option(help="Annexa address whose published ledger key must have signed the pack"),
    ] = None,
    public_key: Annotated[
        list[str] | None,
        typer.Option("--public-key", help="Trusted Ed25519 public key, base64. Repeatable."),
    ] = None,
) -> None:
    trusted: dict[str, str] | None = None
    if server or public_key:
        trusted = {key_id_for(k): k for k in public_key or []}
        if server:
            try:
                trusted.update(_published_key(server))
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                typer.echo(f"Couldn't read the published key from {server}: {exc}", err=True)
                raise typer.Exit(code=2) from exc
    report = verify_pack(pack.read_bytes(), trusted)
    if report.system_name:
        typer.echo(f"System:        {report.system_name} ({report.organisation or 'unknown'})")
        typer.echo(f"Generated:     {report.generated_at}")
    typer.echo(f"Signing key:   {report.key_id or 'none'}")
    typer.echo(f"Signature:     {'valid' if report.signature_ok else 'NOT VALID'}")
    if report.trusted_key is not None:
        typer.echo(f"Trusted key:   {'yes' if report.trusted_key else 'NO'}")
    intact = "intact" if report.files_ok else "NOT INTACT"
    typer.echo(f"Files:         {report.files_checked} checked, {intact}")
    if report.evidence_ok is not None:
        typer.echo(
            f"Evidence:      {report.evidence_entries} entries, "
            f"chain {'valid' if report.evidence_ok else 'BROKEN'}, "
            f"{report.checkpoints_verified} signed checkpoints verified"
        )
    for problem in report.problems:
        typer.echo(f"- {problem}")
    if report.valid:
        typer.echo("The pack is intact and signed.")
        if report.trusted_key is None:
            typer.echo(
                "Compare the signing key with the key_id at "
                "<annexa address>/.well-known/annexa-ledger-key, or pass --server."
            )
        return
    typer.echo("The pack failed verification.", err=True)
    raise typer.Exit(code=1)


@app.command("watch-regulation", help="Check the watched AI Act sources for changes now.")
def watch_regulation() -> None:
    summary = _run(lambda c: c.regulation_watch.check_all())
    typer.echo(
        f"Checked {summary.checked} sources: {summary.changed} changed, "
        f"{summary.failed} couldn't be read, {summary.notified} notifications queued."
    )


JOBS = ("outbox", "checkpoints", "monitoring", "regulation", "retention", "deliveries")


async def _run_jobs(container: Container, chosen: tuple[str, ...]) -> list[str]:
    from annexa.entrypoints.worker import apply_retention, purge_deliveries, relay_outbox

    lines: list[str] = []
    if "outbox" in chosen:
        totals = {"sent": 0, "retried": 0, "failed": 0}
        for _ in range(20):
            summary = await relay_outbox(container)
            for key in totals:
                totals[key] += summary[key]
            if summary["claimed"] == 0:
                break
        lines.append(
            f"outbox: {totals['sent']} sent, {totals['retried']} retried, {totals['failed']} failed"
        )
    if "checkpoints" in chosen:
        signed = await container.evidence.create_checkpoints()
        lines.append(f"checkpoints: {signed} signed")
    if "monitoring" in chosen:
        checked = await container.monitoring.check_all()
        lines.append(f"monitoring: {checked.checked} systems checked, {checked.alerted} alerted")
    if "regulation" in chosen:
        if container.settings.regulation_watch_enabled:
            watched = await container.regulation_watch.check_all()
            lines.append(
                f"regulation: {watched.checked} sources checked, {watched.changed} changed, "
                f"{watched.failed} couldn't be read"
            )
        else:
            lines.append("regulation: switched off")
    if "retention" in chosen:
        removed = await apply_retention(container)
        lines.append(
            f"retention: {removed['evidence']} evidence entries and "
            f"{removed['audit_events']} audit events removed"
        )
    if "deliveries" in chosen:
        purged = await purge_deliveries(container)
        lines.append(f"deliveries: {purged} old webhook deliveries removed")
    return lines


@app.command(
    "run-jobs",
    help="Run the scheduled background jobs once, for hosts without a worker and scheduler.",
)
def run_jobs(
    only: Annotated[
        list[str] | None,
        typer.Option("--only", help=f"Run just these jobs: {', '.join(JOBS)}. Repeatable."),
    ] = None,
) -> None:
    chosen = tuple(only) if only else JOBS
    unknown = [job for job in chosen if job not in JOBS]
    if unknown:
        typer.echo(f"Unknown job: {', '.join(unknown)}. Choose from {', '.join(JOBS)}.", err=True)
        raise typer.Exit(code=2)
    for line in _run(lambda c: _run_jobs(c, chosen)):
        typer.echo(line)
