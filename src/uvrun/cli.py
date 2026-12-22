import shlex
import shutil
import subprocess
import sys

import click
from packaging.version import InvalidVersion, Version
from rich.console import Console

from .config import Config
from .discover import fetch_script_list, normalize_repo_url
from .refresh import refresh_repositories

console = Console()

MIN_UV_VERSION = Version("0.13.4")


def checked_uv() -> str:
    """Check the executable that will download and run the script."""
    executable = shutil.which("uv")
    if executable is None:
        raise click.ClickException(
            f"uv >= {MIN_UV_VERSION} is required. Install uv and add it to PATH."
        )
    try:
        result = subprocess.run(
            [executable, "--version"], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError) as error:
        raise click.ClickException(f"Cannot check uv version: {error}") from error

    fields = result.stdout.split()
    if len(fields) < 2 or fields[0] != "uv":
        raise click.ClickException(f"Unexpected uv version output: {result.stdout.strip()!r}")
    try:
        version = Version(fields[1])
    except InvalidVersion as error:
        raise click.ClickException(f"Invalid uv version: {fields[1]!r}") from error
    if version < MIN_UV_VERSION:
        raise click.ClickException(
            f"uv {version} is affected by the emSign certificate incident. "
            f"Upgrade uv to >= {MIN_UV_VERSION} with its installation method. "
            "See https://docs.astral.sh/uv/getting-started/installation/#upgrading-uv"
        )
    return executable


@click.command(
    help="Run Python scripts from saved GitHub repositories by name.\n\n"
    "An unofficial helper for uv, not the 'uv run' command.",
    # Options uvrun doesn't know belong to the script.
    context_settings={"ignore_unknown_options": True},
)
@click.version_option()
@click.option("--add", "-a", help="Add a GitHub repository URL containing Python scripts")
@click.option("--list", "-l", "show_list_flag", is_flag=True, help="List all available scripts")
@click.argument("script_and_args", nargs=-1, type=click.UNPROCESSED)
@click.option(
    "--uv-args", "-ua", help="Arguments to pass to uv run, e.g. '--uv-args \"--python 3.12\"'"
)
@click.option("--refresh", is_flag=True, help="Pass --refresh flag to uv run command")
def cli(
    add: str | None,
    show_list_flag: bool,
    script_and_args: tuple,
    uv_args: str | None,
    refresh: bool,
) -> None:
    config = Config()

    if not (add is not None or show_list_flag or script_and_args or uv_args is not None or refresh):
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            click.echo(click.get_current_context().get_help())
            return
        from .menu import open_menu

        refresh_saved_repos(config)
        request = open_menu(config)
        if request is not None:
            run_script(request.script.url, request.args)
        return

    if add:
        try:
            add = normalize_repo_url(add)
            scripts = fetch_script_list(add)
            config.add_repo(add, scripts)
            script_count = len(scripts)
            console.print(
                f"[green]Found {script_count} script{'s' if script_count != 1 else ''} "
                "in repository[/green]"
            )
        except Exception as e:
            console.print(f"[red]Failed to add repository: {e}[/red]")
            return

    if show_list_flag or script_and_args:
        refresh_saved_repos(config, skip=add)

    if show_list_flag:
        show_list(config)
        return

    if script_and_args:
        script_name = script_and_args[0]
        script_args = list(script_and_args[1:])

        script_url = config.get_script_url(script_name)
        if script_url:
            run_script(script_url, script_args, uv_args, refresh)
        else:
            raise click.ClickException(
                f"Script {script_name} not found in your saved repositories. "
                "To run a local file, use 'uv run' instead of 'uvrun'."
            )


def run_script(
    script_url: str, script_args: list[str], uv_args: str | None = None, refresh: bool = False
) -> None:
    cmd = [checked_uv(), "run"]
    if uv_args:
        cmd.extend(shlex.split(uv_args))
    if refresh:
        cmd.append("--refresh")
    cmd.extend([script_url] + script_args)
    raise click.exceptions.Exit(subprocess.run(cmd).returncode)


def refresh_saved_repos(config: Config, skip: str | None = None) -> None:
    if not config.config["repos"]:
        return
    with console.status("Checking saved scripts…"):
        failures = refresh_repositories(config, skip=skip)
    for repo, error in failures.items():
        click.echo(f"Cannot refresh {repo}: {error}. Using its saved script list.", err=True)


def show_list(config: Config):
    console.print("[dim]Note: Scripts can be run with or without .py extension[/dim]\n")
    for repo_url, repo_info in config.config["repos"].items():
        console.print(f"[bold blue]{repo_url}[/bold blue]")
        scripts_by_dir = {}
        for script_path in sorted(repo_info["scripts"].values()):
            if script_path in repo_info.get("hidden_scripts", []):
                continue
            dir_name = script_path.rsplit("/", 1)[0] if "/" in script_path else ""
            if dir_name not in scripts_by_dir:
                scripts_by_dir[dir_name] = []
            scripts_by_dir[dir_name].append(script_path)

        for dir_name, scripts in sorted(scripts_by_dir.items()):
            if dir_name:
                console.print(f"  [dim]{dir_name}/[/dim]")
            for script_path in scripts:
                script_name = script_path.split("/")[-1]
                padding = "    " if dir_name else "  "
                console.print(f"{padding}[green]{script_name}[/green]")


def main():
    cli()
