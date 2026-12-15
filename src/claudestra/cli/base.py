"""The Typer app: where a run of the command line begins, the global options, the command groups, the context
every command gets (`ctx.obj`), and bare `claudestra`'s menu. The commands are in a module per group (session.py,
staff.py, tags.py, …) and top.py for those about claudestra itself, each registering itself on `app` or its group
here."""

from __future__ import annotations

import importlib.metadata
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Annotated, Any, cast

import typer
from rich.text import Text
from typer.core import TyperCommand, TyperGroup, TyperOption

from ..actions.config_migrate import ConfigMigrate, needed
from ..context import Context
from ..errors import NoMatch, Refused
from ..ops import migrate, preferences, updates
from ..typer_internals import ClickContext, UsageError, completion_init, hidden_flag
from . import output, prompt, ui
from .state import Cli, Given
from .ui import fail, out

# Without typer's completion protocols a shell asking for completions gets nothing.
completion_init()

GLOBAL_FLAGS = {"json": ["--json"], "yes": ["--yes", "-y"], "dry": ["--dry-run", "-n"]}


def _given(name: str) -> Callable[[Any, Any, bool], None]:
    def callback(ctx: typer.Context, param: Any, value: bool) -> None:
        options = Cli.current().options
        setattr(options, name, getattr(options, name) or value)

    return callback


class Command(TyperCommand):
    """A command that takes --json, --yes and --dry-run after its name too, hidden from its help since `claudestra
    -h` lists them once; each only adds to what was given before the command."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.params += [hidden_flag(flags, f"global_{name}", _given(name)) for name, flags in GLOBAL_FLAGS.items()]


def _usage(e: UsageError) -> Exception:
    """A usage error as every refusal is given: under --json, as {"error": …} on standard error, exiting 2 as typer
    does; otherwise typer's own panel."""
    if not Cli.current().options.json:
        return e
    where = f"{e.ctx.command_path}: " if e.ctx else ""
    return fail(f"usage: {where}{e.format_message()}", 2)


class Group(TyperGroup):
    """A command group which refuses --json for a command with no JSON form, rather than ignoring it, which gives a
    usage error as JSON under --json, and which is the one place a refusal that ends a command becomes its exit:
    the reason on standard error, as JSON under --json, and status 1. A refusal of one thing among several a
    command acts on is that thing's, in the command's `Changes`, and does not end it. A question left unanswered
    ends the command here too, saying so, with its own status."""

    def main(
        self,
        args: Sequence[str] | None = None,
        prog_name: str | None = None,
        complete_var: str | None = None,
        standalone_mode: bool = True,
        windows_expand_args: bool = True,
        **extra: Any,
    ) -> Any:
        """Where a run begins, for claudestra itself (a group under it is never run this way): the command line
        is read here and nowhere else, and the run it makes is the current one until the command has ended."""
        line = sys.argv[1:] if args is None else list(args)
        given = extra.get("obj")
        cli = (
            Cli(line, given.prompter, context=given.context)
            if isinstance(given, Given)
            else Cli(line, prompt.Terminal())
        )
        with cli.active():
            return super().main(line, prog_name, complete_var, standalone_mode, windows_expand_args, **extra)

    def make_context(self, info_name: str | None, args: list[str], parent: Any = None, **extra: Any) -> Any:
        try:
            return super().make_context(info_name, args, parent=parent, **extra)
        except UsageError as e:
            raise _usage(e) from None

    def invoke(self, ctx: ClickContext) -> Any:
        try:
            return super().invoke(ctx)
        except UsageError as e:
            raise _usage(e) from None
        except NoMatch as e:
            raise fail(str(e)) from None
        except Refused as e:
            raise fail(f"refused: {e}") from None
        except prompt.Cancelled as e:
            raise fail("cancelled; nothing changed", e.exit_code) from None

    def resolve_command(self, ctx: ClickContext, args: list[str]) -> Any:
        name, cmd, rest = super().resolve_command(ctx, args)
        if Cli.current().options.json and cmd is not None and getattr(cmd.callback, "text_only", False):
            raise typer.BadParameter(f"{ctx.command_path} {name} has no JSON form; leave out --json")
        return name, cmd, rest


class Commands(typer.Typer):
    """A group of claudestra's commands: claudestra itself, or a group under it. A bare group under it shows its
    help, as `-h` does."""

    def __init__(self, help: str, **settings: Any) -> None:
        super().__init__(
            cls=Group,
            help=help,
            rich_markup_mode="rich",
            context_settings={"help_option_names": ["-h", "--help"]},
            **settings,
        )

    def command(self, name: str | None = None, **settings: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        return super().command(name, cls=Command, **settings)

    def group(self, name: str, help: str) -> Commands:
        """A group under this one, listed by `--help` and the menu in the order the groups are made."""
        g = Commands(help, no_args_is_help=True)
        self.add_typer(g, name=name)
        return g


app = Commands(
    "claudestra: orchestrate Claude Code sessions as a long-lived staff, with a chain of command (docs/design.md). Bare `claudestra` at a terminal opens a menu.",
    pretty_exceptions_show_locals=False,
    add_completion=False,  # `claudestra install completion` installs it, for claudestra and clost
    result_callback=lambda result, **_: output.show(result),  # what every command returns, printed one way
)

session_app = app.group("session", "Any session: list, read, run, begin, refile, rename and move it between machines.")
staff_app = app.group(
    "staff", "The staff: hire, dismiss, rotate and describe staffers, and set their scope and autostart."
)
open_items_app = app.group("open-items", "A manager's open items: what is left in its project, and who holds it.")
trash_app = app.group("trash", "The trash: move sessions to it, restore and purge them.")
machine_app = app.group("machine", "The machines trust.yaml describes: list, add and remove them.")
permissions_app = app.group("permissions", "Who may take each action, and changing it where the defaults allow.")
preferences_app = app.group("preferences", "The user's preferences, which sessions follow.")
config_app = app.group("config", "trust.yaml and staff.d/ as files: show, check and migrate them.")
install_app = app.group(
    "install",
    "Install claudestra's parts on this machine one at a time; `setup` walks through them all.",
)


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
    cli = Cli.current()
    options = cli.options
    options.json, options.yes, options.dry = options.json or as_json, yes, dry
    # A caller in this process may hand the command line its context; a command run from a shell has none, and
    # gets the real one. No option and no variable chooses it.
    c = cli.context = cli.context or Context.production(home, config)
    ctx.with_resource(c.active())
    ctx.obj = c
    _keep_record(c)
    if c.restricted and not cli.asks_for_help:
        # First, before any output, and on stderr so a command's --json stays clean. Help is the same for
        # everyone, so it goes without.
        ui.err.print(Text(Context.RESTRICTED, style="bold yellow"))
        ui.err.print(Text(c.caller_line(), style="yellow"))
    if prompt.interactive() and not c.restricted and not c.overridden:
        _remind(c)
    migrating = ctx.invoked_subcommand == "config" and "migrate" in cli.words
    if output.offering() and not c.restricted and not cli.asks_for_help and not migrating:
        _offer_migration(c)
    if ctx.invoked_subcommand is None:
        if not prompt.interactive():
            out.print(ctx.get_help())
            raise typer.Exit(0)
        return menu(ctx)


def _aside(what: str, work: Callable[[], None], expected: tuple[type[Exception], ...]) -> None:
    """Work done beside a command, which is never worth a failed one. What it can be expected to fail on (a
    folder that cannot be written, a file that does not read) is passed over in silence. Anything else is a fault
    in claudestra, so it is said on standard error, and the command goes on."""
    try:
        work()
    except expected:
        return
    except Exception as e:  # noqa: BLE001 - shown, and the command it stood beside still runs
        ui.err.print(Text(f"claudestra could not {what} ({type(e).__name__}: {e}); the command goes on", style="dim"))


def _keep_record(c: Context) -> None:
    """This machine's record in the config folder of what it runs and reads, rewritten only when that changed, so
    that another machine sharing the folder knows before it migrates."""

    def keep() -> None:
        if c.trust.trust_file.is_file():
            migrate.keep_record(c.trust.config, c.machine.hostname, importlib.metadata.version("claudestra"))

    _aside("keep this machine's record of the layouts it reads", keep, (OSError,))


# The reason can run to several lines; `config migrate --dry-run` gives it in full, as its refusal.
NOT_MIGRATED = "the config is not migrated yet; `claudestra config migrate --dry-run` says why"


def _offer_migration(c: Context) -> None:
    """An older trust.yaml, or a staff file claudestra did not write, is offered its migration before the command
    runs, on standard error so the command's own output stays as it is; declined, the command runs on, and
    anything that would change trust.yaml refuses until it is migrated. It is offered only where it could be
    taken: where the migration is refused (the caller may not, or another machine does not read the new layout
    yet) a terminal gets one dim line saying so and naming the command that says why, and anything else nothing."""
    if not needed(c.trust.config):
        return
    try:
        ConfigMigrate().perform(lambda plan: False)
    except Refused:
        if output.asking():
            ui.err.print(Text(NOT_MIGRATED, style="dim"))
        return
    offer = output.Changes(console=ui.err)
    offer.say(Text("claudestra's config is not all in the layout this claudestra writes:", style="yellow"))
    offer.offer("config migrate", ConfigMigrate(), "Migrate it now?", yes_takes=False)
    change = offer.changes[-1]
    if not change.refused:
        offer.say(Text("migrated", style="green") if change.done else Text("not migrated", style="dim"))


def _remind(c: Context) -> None:
    """At the user's terminal, a newer release, unless the user turned reminders off."""

    def remind() -> None:
        if preferences.load(c.trust.config).get("update-reminders") == "no":
            return
        if note := updates.reminder(c.paths.cache, importlib.metadata.version("claudestra")):
            ui.err.print(Text(note, style="dim"))

    # A preferences file that does not read is `config check`'s to report, not a reminder's.
    _aside("look for a newer release", remind, (OSError, Refused))


@app.command("help")
@ui.text_only
def help_(ctx: typer.Context) -> None:
    """Show this help, as -h does."""
    out.print((ctx.parent or ctx).get_help())


@app.command("version")
@ui.text_only
def version_() -> None:
    """Print claudestra's version, as -v does."""
    _version(True)


def _commands(ctx: typer.Context) -> dict[str, Any]:
    """Every visible command by its full name, a group's as "group command"."""
    found: dict[str, Any] = {}
    top = cast(TyperGroup, ctx.command)  # claudestra itself, which is a group
    for n in top.list_commands(ctx):
        cmd = top.get_command(ctx, n)
        if cmd is None or cmd.hidden or n in ("help", "version"):
            continue
        if isinstance(cmd, TyperGroup):
            under = {m: cmd.get_command(ctx, m) for m in cmd.list_commands(ctx)}
            found |= {f"{n} {m}": sub for m, sub in under.items() if sub is not None and not sub.hidden}
        else:
            found[n] = cmd
    return found


def menu(ctx: typer.Context) -> output.Result | None:
    """Every visible command, a group's by its full name, chosen by name; it then asks for what it needs."""
    commands = _commands(ctx)
    choice = prompt.select(
        "claudestra",
        [(n, (Text(n, style="bold"), cmd.get_short_help_str(60))) for n, cmd in commands.items()],
        "a command",
    )
    # Parsed as if typed with only what it requires, asked for here, so the command's own pickers ask for the rest.
    # A group itself is not parsed, since a bare group shows its help.
    cmd = commands[choice]
    with cmd.make_context(choice, _required(cmd), parent=ctx) as sub:
        return cmd.invoke(sub)


def _required(cmd: TyperCommand) -> list[str]:
    """What a command cannot be run without, typed at the terminal: each required parameter, as its command line
    gives it."""
    given: list[str] = []
    for param in cmd.params:
        if param.required:
            name = param.human_readable_name.lower()
            value = prompt.text(f"{name.capitalize()}:", name)
            given += [param.opts[0], value] if isinstance(param, TyperOption) else [value]
    return given
