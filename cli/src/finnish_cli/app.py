import os

os.environ["INQUIRERPY_MOUSE_SUPPORT"] = "true"

from rich.console import Console

from finnish_cli.display import markup_safe

# Redirect stdout temporarily during uralicNLP initialization if needed
console = Console()


def show_model_notice(level: str, message: str) -> None:
    """Show a model warning prominently, or a note quietly."""
    from rich.panel import Panel

    text = markup_safe(message, keep_newlines=True)
    if level != "warning":
        console.print(f"[dim]{text}[/dim]")
        return
    console.print(
        Panel(
            text,
            title="[bold]Model check failed[/bold]",
            border_style="bold red",
        )
    )


def main(*, debug: bool = False):
    try:
        # Import inside try block so we can see loading message
        from finnish_cli.store import load_active_vocab
        from finnish_cli.engine import (
            ModelRejected,
            ensure_model_downloaded,
            require_verified_model,
        )
        from finnish_cli.ui.menu import run_menu

        try:
            with console.status(
                "[bold green]Loading NLP model & vocabulary...[/bold green]",
                spinner="dots",
            ):
                ensure_model_downloaded("fin")
                notice = require_verified_model("fin")
                nouns, verbs = load_active_vocab()
        except ModelRejected as rejected:
            # The answer files don't match the manifest: don't drill with them.
            show_model_notice("warning", str(rejected))
            return 1

        if notice:
            show_model_notice(*notice)

        console.print(
            f"[dim]Loaded {len(nouns)} nouns/adjectives and {len(verbs)} verbs.[/dim]"
        )
        print("\n")
        run_menu()

    except KeyboardInterrupt:
        console.print("\n[yellow]Näkemiin![/yellow]")
        return 0
    except Exception as e:
        console.print("[bold red]Finnish Drill could not start.[/bold red]")
        console.print(markup_safe(e, keep_newlines=True))
        console.print(
            "[yellow]Check your network connection, free disk space, and write "
            "permissions for the UralicNLP data directory, then retry.[/yellow]"
        )
        console.print(
            "[dim]Run with --debug or FINNISH_DRILL_DEBUG=1 for a traceback.[/dim]"
        )
        if debug or os.environ.get("FINNISH_DRILL_DEBUG") == "1":
            console.print_exception()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
