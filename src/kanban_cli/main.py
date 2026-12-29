"""Top-level Click group for the ``chronikon`` / ``kanban`` CLI."""
from __future__ import annotations
import click

from .card_cmd import board_cmd, card_cmd
from .inspect_cmd import inspect_cmd
from .probe_cmd import probe_cmd
from .schema_cmd import schema_cmd


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.option("--config", "config_path", default=None, help="Explicit TOML config file.")
@click.option(
    "--no-local-config",
    is_flag=True,
    default=False,
    help="Ignore .chronikon.toml / chronikon.toml in CWD.",
)
@click.option(
    "--mode",
    type=click.Choice(["local", "sqlite", "http", "mongo"], case_sensitive=False),
    default=None,
    help="Explicit storage/transport mode.",
)
@click.option("--sqlite", "sqlite_path", default=None, help="Local SQLite database path.")
@click.option("--api-base-url", default=None, help="Remote HTTP API base URL.")
@click.option("--api-token", default=None, help="Remote HTTP bearer token.")
@click.option("--mongo-url", default=None, help="MongoDB connection URL.")
@click.option("--db", "db_name", default=None, help="MongoDB database name.")
@click.option("--actor", default=None, help="Actor stamped on writes.")
@click.pass_context
def main(
    ctx: click.Context,
    config_path: str | None,
    no_local_config: bool,
    mode: str | None,
    sqlite_path: str | None,
    api_base_url: str | None,
    api_token: str | None,
    mongo_url: str | None,
    db_name: str | None,
    actor: str | None,
):
    """chronikon — schema-driven, event-sourced work chronicle & kanban engine.

    Common flows:
      chronikon schema register <file.py> --collection <name>
      chronikon board list
      chronikon card create -b <board> -f title="Fix bug" --json
      chronikon card list -b <board> --json
      chronikon card move -b <board> <handle> <status>
      chronikon card comment -b <board> <handle> "note"
      chronikon card history -b <board> <handle>
      chronikon inspect collections
      chronikon probe <board> <mcp_tool> [args...]

    Config precedence:
      CLI flags > CHRONIKON_*/KANBAN_* env > CWD .chronikon.toml > ~/.config/chronikon/config.toml
    """
    ctx.ensure_object(dict)
    ctx.obj = {
        "config_path": config_path,
        "allow_local_config": not no_local_config,
        "mode": mode,
        "sqlite_path": sqlite_path,
        "api_base_url": api_base_url,
        "api_token": api_token,
        "mongo_url": mongo_url,
        "db_name": db_name,
        "actor": actor,
    }


main.add_command(board_cmd)
main.add_command(card_cmd)
main.add_command(schema_cmd)
main.add_command(inspect_cmd)
main.add_command(probe_cmd)


if __name__ == "__main__":
    main()
