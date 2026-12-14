"""The Typer app: the global options, the command groups, the context every command gets, and bare
`claudestra`'s menu. The commands are in a module per group (session.py, staff.py, tags.py, …) and top.py for
those about claudestra itself, each registering itself on `app` or its group here."""

from __future__ import annotations

import importlib.metadata
import sys
from pathlib import Path
from typing import Annotated

import questionary
import typer
from rich.text import Text
from typer._click.exceptions import UsageError  # typer bundles its own click, which it does not re-export
from typer._completion_classes import completion_init
from typer.core import TyperGroup

from ..actions.base import FS_CHECKS, preamble  # noqa: F401 - the commands import FS_CHECKS from here
from ..caller import Caller
from ..context import Context
from ..errors import Refused
from ..model import Model
from . import output, ui
from .ui import fail, out

# Typer loads its shells' completion protocols only with its own --install-completion, which claudestra
# replaces with `install completion`; without them a shell asking for completions gets nothing.
completion_init()


def _usage(e: UsageError, args: list[str] | None = None) -> Exception:
    """A usage error as every refusal is given: under --json, as {"error": …} on standard error, exiting 2 as typer
    does; otherwise typer's own panel."""
    line = list(sys.argv[1:] if args is None else args)
    line = line[: line.index("--")] if "--" in line else line
    if not (ui.OPTIONS.json or "--json" in line):
        return e
    where = f"{e.ctx.command_path}: " if e.ctx else ""
    return fail(f"usage: {where}{e.format_message()}", 2)


class Group(TyperGroup):
    """A command group whose commands each take the global options after their names too, which refuses
    --json for a command with no JSON form, rather than ignoring it, and which gives a usage error as JSON
    under --json."""

    def make_context(self, info_name, args, parent=None, **extra):
        try:
            return super().make_context(info_name, args, parent=parent, **extra)
        except UsageError as e:
            raise _usage(e, args) from None

    def invoke(self, ctx: typer.Context):
        try:
            return super().invoke(ctx)
        except UsageError as e:
            raise _usage(e) from None

    def get_command(self, ctx: typer.Context, name: str):
        cmd = super().get_command(ctx, name)
        if (
            cmd is not None
            and not hasattr(cmd, "list_commands")
            and not any(p.name == "global_json" for p in cmd.params)
        ):
            cmd.params += ui.global_options()
        return cmd

    def resolve_command(self, ctx: typer.Context, args: list[str]):
        if ctx.parent is None:  # claudestra itself, before its callback: --json after the command counts too
            line = args[: args.index("--")] if "--" in args else args
            ui.OPTIONS.json = bool(ctx.params.get("as_json")) or "--json" in line
        name, cmd, rest = super().resolve_command(ctx, args)
        if ui.OPTIONS.json and cmd is not None and getattr(cmd.callback, "text_only", False):
            raise typer.BadParameter(f"{ctx.command_path} {name} has no JSON form; leave out --json")
        return name, cmd, rest


app = typer.Typer(
    cls=Group,
    help="claudestra: orchestrate Claude Code sessions as a long-lived staff, with a chain of command (docs/design.md). Bare `claudestra` at a terminal opens a menu.",
    rich_markup_mode="rich",
    context_settings={"help_option_names": ["-h", "--help"]},
    pretty_exceptions_show_locals=False,
    add_completion=False,  # `claudestra install completion` installs it, for claudestra and clost
    result_callback=lambda result, **_: output.show(result),  # what every command returns, printed one way
)


# The command groups, each registered here so that `--help` and the menu list them in this order. A bare
# group shows its help, as `-h` does.
def _group(name: str, help: str) -> typer.Typer:
    g = typer.Typer(
        cls=Group,
        help=help,
        rich_markup_mode="rich",
        no_args_is_help=True,
        context_settings={"help_option_names": ["-h", "--help"]},
    )
    app.add_typer(g, name=name)
    return g


session_app = _group("session", "Any session: list, read, run, begin, refile, rename and move it between machines.")
staff_app = _group(
    "staff", "The staff: hire, dismiss, rotate and describe staffers, and set their scope and autostart."
)
open_items_app = _group("open-items", "A manager's open items: what is left in its project, and who holds it.")
trash_app = _group("trash", "The trash: move sessions to it, restore and purge them.")
machine_app = _group("machine", "The machines trust.yaml describes: list, add and remove them.")
permissions_app = _group("permissions", "Who may take each action, and changing it where the defaults allow.")
preferences_app = _group("preferences", "The user's preferences, which sessions follow.")
config_app = _group("config", "trust.yaml and staff.d/ as files: show, check and migrate them.")
install_app = _group(
    "install",
    "Install claudestra's parts on this machine one at a time; `setup` walks through them all.",
)


class Ctx:
    """The command line's view of the context (claudestra.context): its attributes, with a refusal
    turned into an exit with the reason."""

    def __getattr__(self, name: str):
        return getattr(Context.current(), name)

    @property
    def machines(self):
        return Context.current().trust.machines

    def fresh(self) -> Model:
        return Context.current().refresh()

    def act(self, needs: list[str]) -> Caller:
        try:
            return preamble(Context.current(), needs)
        except Refused as e:
            raise fail(f"refused: {e}") from None

    def session(self, ref: str):
        """Context.session, with a refusal turned into an exit with the reason."""
        try:
            return Context.current().session(ref)
        except Refused as e:
            raise fail(str(e)) from None

    def staffer(self, ref: str):
        """Context.staffer, with a refusal turned into an exit with the reason."""
        try:
            return Context.current().staffer(ref)
        except Refused as e:
            raise fail(str(e)) from None


def refusing(fn):
    """Run fn, turning a refusal into an exit with the reason."""
    try:
        return fn()
    except Refused as e:
        raise fail(f"refused: {e}") from None


def _version(value: bool) -> None:
    """`--version`: what claudestra's plugin compares with the version it pins."""
    if value:
        print(importlib.metadata.version("claudestra"))
        raise typer.Exit(0)


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    home: Annotated[
        Path | None, typer.Option(hidden=True, file_okay=False, help="A home folder other than ~ (tests).")
    ] = None,
    config: Annotated[
        Path | None,
        typer.Option(
            hidden=True, file_okay=False, help="A config folder other than $XDG_CONFIG_HOME/claudestra (tests)."
        ),
    ] = None,
    version: Annotated[
        bool,
        typer.Option("--version", "-v", is_eager=True, callback=_version, help="Print claudestra's version and exit."),
    ] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON, for scripts; errors too.")] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask before changing anything.")] = False,
    dry: Annotated[bool, typer.Option("--dry-run", "-n", help="Say what would happen, and do nothing.")] = False,
) -> output.Result | None:
    """Each of --json, --yes and --dry-run may also follow the command it is for."""
    # --json is known before the command runs, wherever it was given (Group.resolve_command)
    ui.OPTIONS.json = as_json or (ctx.invoked_subcommand is not None and ui.OPTIONS.json)
    ui.OPTIONS.yes, ui.OPTIONS.dry = yes, dry
    # A caller in this process may hand the command line its context; a command run from a shell has none, and
    # gets the real one. No option and no variable chooses it.
    c = ctx.obj if isinstance(ctx.obj, Context) else Context.production(home, config)
    ctx.with_resource(c.active())
    ctx.obj = Ctx()
    _keep_record(c)
    if c.restricted and not _asks_for_help():
        # First, before any output, and on stderr so a command's --json stays clean.
        ui.err.print(Text(Context.RESTRICTED, style="bold yellow"))
        ui.err.print(Text(c.caller_line(), style="yellow"))
    if ui.interactive() and not c.restricted and not c.overridden:
        _remind(c)
    if ui.interactive() and not c.restricted and not _asks_for_help() and not ui.OPTIONS.json:
        _offer_migration(c)
    if ctx.invoked_subcommand is None:
        if not ui.interactive():
            out.print(ctx.get_help())
            raise typer.Exit(0)
        return menu(ctx)


def _keep_record(c: Context) -> None:
    """This machine's record in the config folder of what it runs and reads, rewritten only when that changed, so
    that another machine sharing the folder knows before it migrates. Never in the way of a command."""
    from ..ops import migrate

    try:
        if c.trust.trust_file.is_file():
            migrate.keep_record(c.trust.config, c.machine.hostname, importlib.metadata.version("claudestra"))
    except Exception:  # noqa: BLE001 - a record is never worth a failed command
        return


def _asks_for_help() -> bool:
    """Help is the same for everyone, so it goes without the restricted-mode banner."""
    import sys

    args = sys.argv[1:]
    return any(a in ("-h", "--help") for a in args) or args[:1] == ["help"]


def _offer_migration(c: Context) -> None:
    """At the user's terminal, an older trust.yaml, or a staff file claudestra did not write, is offered its
    migration before the command runs; declined, the command runs on, and anything that would change trust.yaml
    refuses until it is migrated."""
    import sys

    from ..actions.config_migrate import ConfigMigrate, needed

    if not needed(c.trust.config) or "migrate" in sys.argv[1:4]:
        return
    ui.err.print(Text("claudestra's config is not all in the layout this claudestra writes:", style="yellow"))
    try:
        ConfigMigrate().perform(ui.go_ahead(False, False, prompt="Migrate it now?", console=ui.err))
    except (Refused, typer.Exit) as e:
        ui.err.print(Text(f"not migrated{f': {e}' if isinstance(e, Refused) else ''}", style="dim"))


def _remind(c: Context) -> None:
    """At the user's terminal, a newer release, unless the user turned reminders off. Never in the way of a command."""
    from ..ops import preferences, updates

    try:
        if preferences.load(c.trust.config).get("update-reminders") == "no":
            return
        if note := updates.reminder(c.paths.cache, importlib.metadata.version("claudestra")):
            ui.err.print(Text(note, style="dim"))
    except Exception:  # a reminder is never worth a failed command
        return


@app.command("help")
@ui.text_only
def help_(ctx: typer.Context) -> None:
    """Show this help, as -h does."""
    out.print(ctx.parent.get_help())


@app.command("version")
@ui.text_only
def version_() -> None:
    """Print claudestra's version, as -v does."""
    _version(True)


def _commands(ctx: typer.Context) -> dict[str, tuple]:
    """Every visible command by its full name, a group's as "group command": (its path of click commands)."""
    out: dict[str, tuple] = {}
    top = ctx.command
    for n in top.list_commands(ctx):  # type: ignore[attr-defined]
        cmd = top.get_command(ctx, n)  # type: ignore[attr-defined]
        if cmd.hidden or n in ("help", "version"):
            continue
        if hasattr(cmd, "list_commands"):
            for m in cmd.list_commands(ctx):
                sub = cmd.get_command(ctx, m)
                if not sub.hidden:
                    out[f"{n} {m}"] = ((n, cmd), (m, sub))
        else:
            out[n] = ((n, cmd),)
    return out


def menu(ctx: typer.Context) -> output.Result | None:
    """Every visible command, a group's by its full name, chosen by name; it then asks for what it needs."""
    commands = _commands(ctx)
    choices = [
        questionary.Choice(f"{n:<26} {path[-1][1].get_short_help_str(60)}", value=n) for n, path in commands.items()
    ]
    choice = questionary.select(
        "claudestra", choices=choices, use_search_filter=True, use_jk_keys=False, instruction="(type to filter)"
    ).ask()
    if choice is None:
        raise typer.Exit(130)
    # Parsed as if typed with no arguments, so the command's own pickers ask for what it needs.
    # A group itself is not parsed, since a bare group shows its help.
    cmd = commands[choice][-1][1]
    with cmd.make_context(choice, [], parent=ctx) as sub:
        return cmd.invoke(sub)
