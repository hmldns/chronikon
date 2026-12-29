"""`probe <collection> <tool> [args]` — spawn the MCP server via stdio, call
one tool, and print the result.

Lazily imports ``mcp`` so base CLI installs without the ``[mcp]`` extra keep
working for ``schema``, ``inspect``, ``board``, and ``card`` commands.
"""
from __future__ import annotations
import asyncio
import json
import os
import sys

import click
from rich.console import Console
from rich.json import JSON

from ._runtime import parse_kv_pairs

console = Console()


async def _probe(
    collection: str,
    tool: str,
    kwargs: dict,
    api_base_url: str | None,
    api_token: str | None,
    actor: str | None,
    *,
    mode: str | None = None,
    sqlite_path: str | None = None,
) -> dict | list:
    try:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError as e:
        raise click.ClickException(
            "probe requires the MCP extra (`pip install chronikon[mcp]`)"
        ) from e

    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", "/tmp"),
    }
    if "XDG_CONFIG_HOME" in os.environ:
        env["XDG_CONFIG_HOME"] = os.environ["XDG_CONFIG_HOME"]
    if "XDG_DATA_HOME" in os.environ:
        env["XDG_DATA_HOME"] = os.environ["XDG_DATA_HOME"]

    args = ["-m", "kanban_mcp.server", "--collection", collection]
    if mode:
        args.extend(["--mode", mode])
    if sqlite_path:
        args.extend(["--sqlite", sqlite_path])
    if mode != "local" and not sqlite_path:
        env["KANBAN_API_BASE_URL"] = api_base_url or os.environ.get(
            "CHRONIKON_API_BASE_URL"
        ) or os.environ.get("KANBAN_API_BASE_URL", "http://127.0.0.1:8765")
        token = (
            api_token
            if api_token is not None
            else (
                os.environ.get("CHRONIKON_API_TOKEN")
                or os.environ.get("KANBAN_API_TOKEN")
            )
        )
        if token:
            env["KANBAN_API_TOKEN"] = token
    if actor:
        args.extend(["--actor", actor])

    params = StdioServerParameters(
        command=sys.executable,
        args=args,
        env=env,
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool, kwargs)
            if result.structuredContent is not None:
                return result.structuredContent
            texts = [getattr(c, "text", None) for c in result.content]
            joined = "\n".join(t for t in texts if t)
            try:
                return json.loads(joined)
            except json.JSONDecodeError:
                return {"raw": joined}


@click.command("probe")
@click.argument("collection")
@click.argument("tool")
@click.argument("kwargs", nargs=-1)
@click.option("--field", "-f", "fields_args", multiple=True)
@click.option("--filter", "filter_args", multiple=True)
@click.option("--api-base-url", default=None)
@click.option("--api-token", default=None)
@click.option("--actor", default=None)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def probe_cmd(
    ctx: click.Context,
    collection: str,
    tool: str,
    kwargs: tuple[str, ...],
    fields_args: tuple[str, ...],
    filter_args: tuple[str, ...],
    api_base_url: str | None,
    api_token: str | None,
    actor: str | None,
    as_json: bool,
):
    """Call ONE MCP tool on the kanban-<collection> server and print result."""
    opts = ctx.obj or {}
    parsed_kwargs = parse_kv_pairs(kwargs)
    if fields_args:
        parsed_kwargs.setdefault("fields", {}).update(parse_kv_pairs(fields_args))
    if filter_args:
        parsed_kwargs.setdefault("field_filters", {}).update(parse_kv_pairs(filter_args))

    eff_mode = opts.get("mode")
    eff_sqlite = opts.get("sqlite_path")
    eff_api = api_base_url or opts.get("api_base_url")
    eff_token = api_token if api_token is not None else opts.get("api_token")
    eff_actor = actor or opts.get("actor")

    if eff_mode or eff_sqlite:
        result = asyncio.run(
            _probe(
                collection,
                tool,
                parsed_kwargs,
                eff_api,
                eff_token,
                eff_actor,
                mode=eff_mode,
                sqlite_path=eff_sqlite,
            )
        )
    else:
        result = asyncio.run(
            _probe(collection, tool, parsed_kwargs, eff_api, eff_token, eff_actor)
        )

    if as_json:
        click.echo(json.dumps(result, indent=2, default=str))
        return

    console.print(f"[bold cyan]{tool}[/bold cyan] on [bold]{collection}[/bold]:")
    console.print(JSON(json.dumps(result, default=str)))
