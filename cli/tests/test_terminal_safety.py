"""Outside text (imported words, online set paths) is shown inert (#77)."""

import io

import pytest
from rich.console import Console

import finnish_cli.cli as cli_module
from finnish_cli.cli import main
from finnish_cli.display import markup_safe, sanitize_terminal
from finnish_cli.store import VocabularyStore
from finnish_cli.ui import vocabulary
from finnish_cli.ui.drill import ask_question
from finnish_core.importer import import_vocabulary
from finnish_core.questions import Question
from remote_fakes import FILES, FakeGitHub, fake_analyze

from finnish_cli.remote import RemoteRepository

ESC = "\x1b"
OSC8_LINK = f"{ESC}]8;;https://evil.invalid{ESC}\\click{ESC}]8;;{ESC}\\"
TITLE = f"{ESC}]0;pwned\x07"
RICH_LINK = "[link=https://evil.invalid]house[/link]"


def terminal_console() -> tuple[Console, io.StringIO]:
    """A console that writes real terminal codes (colors, OSC 8 links)."""
    buffer = io.StringIO()
    # No highlighting, so the text is not split by color codes.
    console = Console(file=buffer, force_terminal=True, highlight=False, width=200)
    return console, buffer


class Prompt:
    def __init__(self, *replies):
        self.replies = iter(replies)

    def prompt(self, _message):
        return next(self.replies)


# --- the helpers -------------------------------------------------------------


@pytest.mark.parametrize(
    "raw, shown",
    [
        (f"talo{ESC}[31m", "talo[31m"),
        (OSC8_LINK, "]8;;https://evil.invalid\\click]8;;\\"),
        (TITLE, "]0;pwned"),
        ("a\x9b31mb", "a31mb"),  # C1 CSI
        ("a\x00b\x7fc\rd\x08e", "abcde"),
        ("koira\tdog", "koira\tdog"),
        ("two\nlines", "twolines"),
    ],
)
def test_sanitize_removes_control_characters_but_keeps_tabs(raw, shown):
    assert sanitize_terminal(raw) == shown


def test_sanitize_can_keep_newlines():
    assert sanitize_terminal(f"one\n{ESC}two", keep_newlines=True) == "one\ntwo"


def test_markup_safe_escapes_rich_markup():
    console, buffer = terminal_console()
    console.print(f"[bold]{markup_safe(RICH_LINK)}[/bold]")
    out = buffer.getvalue()
    assert RICH_LINK in out
    assert f"{ESC}]8;" not in out


# --- the drill prompt --------------------------------------------------------


def test_a_closing_tag_in_a_translation_does_not_crash_the_drill():
    console, buffer = terminal_console()
    question = Question(
        "noun:talo", "Word", "talo", "house[/i]", "Partitive", ("taloa",)
    )

    outcome, _ = ask_question(question, prompt_session=Prompt("q"), output=console)

    assert outcome.action == "quit"
    assert "house[/i]" in buffer.getvalue()


def test_a_rich_link_in_a_word_is_shown_as_text():
    console, buffer = terminal_console()
    question = Question(
        "noun:talo", "Word", RICH_LINK, "house", "Partitive", ("taloa",)
    )

    ask_question(question, prompt_session=Prompt("q"), output=console)

    out = buffer.getvalue()
    assert RICH_LINK in out
    assert f"{ESC}]8;" not in out


def test_escape_sequences_in_a_word_never_reach_the_terminal():
    console, buffer = terminal_console()
    question = Question(
        "noun:talo",
        "Word",
        f"talo{TITLE}",
        f"house{OSC8_LINK}",
        "Partitive",
        ("taloa",),
    )

    ask_question(question, prompt_session=Prompt("h", "q"), output=console)

    out = buffer.getvalue()
    assert f"{ESC}]" not in out
    assert "\x07" not in out


def test_markup_in_answers_and_hints_is_shown_as_text():
    console, buffer = terminal_console()
    question = Question("noun:x", "Word", "x", "y", "Partitive", ("[/b]",))

    outcome, feedback = ask_question(
        question, prompt_session=Prompt("h", ""), output=console
    )
    console.print(feedback)

    assert outcome.action == "skip"
    assert "[/b]" in buffer.getvalue()


# --- imported and online sets ------------------------------------------------


def _preview(fin: str, eng: str):
    return import_vocabulary(
        f"{fin}\t{eng}\n".encode(),
        analyzer=lambda fin, eng: ("N", fin),
        name="x",
    )


def test_cli_import_preview_strips_escapes(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(
        cli_module, "VocabularyStore", lambda: VocabularyStore(tmp_path)
    )
    monkeypatch.setattr(
        cli_module,
        "analyze_vocabulary_source",
        lambda *_, **__: _preview(f"talo{TITLE}", f"house{OSC8_LINK}"),
    )

    assert main(["vocab", "import", "lesson", "words.csv", "--yes"]) == 0

    out = capsys.readouterr().out
    assert ESC not in out and "\x07" not in out
    assert "Accepted talo]0;pwned" in out


def test_interactive_import_preview_escapes_markup(monkeypatch, tmp_path):
    console, buffer = terminal_console()
    monkeypatch.setattr(vocabulary, "console", console)

    class Confirm:
        def execute(self):
            return False

    monkeypatch.setattr(vocabulary.inquirer, "confirm", lambda **_: Confirm())

    preview = _preview(f"talo{TITLE}", RICH_LINK + "[/i]")
    vocabulary._review_and_install(VocabularyStore(tmp_path), "x", preview)

    out = buffer.getvalue()
    assert RICH_LINK + "[/i]" in out
    assert f"{ESC}]" not in out


def _evil_repository(monkeypatch, tmp_path, files):
    github = FakeGitHub(files)
    monkeypatch.setattr(
        cli_module,
        "RemoteRepository",
        lambda spec=None: RemoteRepository("owner/sets", fetch=github),
    )
    monkeypatch.setattr(
        cli_module, "VocabularyStore", lambda: VocabularyStore(tmp_path)
    )
    monkeypatch.setattr(cli_module, "analyze_vocabulary_source", fake_analyze)
    return github


def test_vocab_browse_strips_escapes_from_remote_paths(monkeypatch, tmp_path, capsys):
    evil = f"sets/x{OSC8_LINK}{TITLE}.csv"
    _evil_repository(monkeypatch, tmp_path, {**FILES, evil: b"talo;house\n"})

    assert main(["vocab", "browse"]) == 0

    out = capsys.readouterr().out
    assert ESC not in out and "\x07" not in out
    assert "x]8;;https://evil.invalid" in out


def test_vocab_update_strips_escapes_from_remote_paths(monkeypatch, tmp_path, capsys):
    github = _evil_repository(monkeypatch, tmp_path, FILES)
    assert main(["vocab", "get", "starter/verbs", "--yes"]) == 0
    capsys.readouterr()

    # The installed set's file moves to a path full of escape sequences, so
    # `vocab update` prints that path. It can't be fetched; that's fine here.
    data = github.files.pop("sets/starter/verbs.csv") + "sanoa;to say\n".encode()
    github.files[f"sets/starter/verbs{TITLE}.csv"] = data

    main(["vocab", "update", "--yes"])

    captured = capsys.readouterr()
    assert ESC not in captured.out + captured.err
    assert "\x07" not in captured.out + captured.err


def test_interactive_update_escapes_remote_paths(monkeypatch, tmp_path):
    console, buffer = terminal_console()
    monkeypatch.setattr(vocabulary, "console", console)

    class Update:
        class local:
            name = "verbs"

        class remote:
            path = f"sets/{RICH_LINK}[/i]{TITLE}.csv"

    monkeypatch.setattr(vocabulary, "find_updates", lambda repository, store: [Update])
    monkeypatch.setattr(
        vocabulary, "analyze_remote_set", lambda *_, **__: _preview("talo", "house")
    )
    monkeypatch.setattr(vocabulary, "_review_and_install", lambda *_: True)

    vocabulary._update_online(VocabularyStore(tmp_path), repository=object())

    out = buffer.getvalue()
    assert f"sets/{RICH_LINK}[/i]]0;pwned.csv" in out
    assert f"{ESC}]" not in out
