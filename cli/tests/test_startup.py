import sys
import types

import pytest

from finnish_cli import app as application


def test_startup_failure_is_actionable_without_a_traceback(monkeypatch, capsys):
    data_module = types.ModuleType("finnish_cli.store")
    data_module.load_active_vocab = lambda: (_ for _ in ()).throw(OSError("disk full"))
    engine_module = types.ModuleType("finnish_cli.engine")
    engine_module.ModelRejected = type("ModelRejected", (Exception,), {})
    engine_module.ensure_model_downloaded = lambda language: None
    engine_module.require_verified_model = lambda language: None
    menu_module = types.ModuleType("finnish_cli.ui.menu")
    menu_module.run_menu = lambda: None
    monkeypatch.setitem(sys.modules, "finnish_cli.store", data_module)
    monkeypatch.setitem(sys.modules, "finnish_cli.engine", engine_module)
    monkeypatch.setitem(sys.modules, "finnish_cli.ui.menu", menu_module)

    assert application.main() == 1

    output = capsys.readouterr()
    assert "could not start" in output.out
    assert "network connection" in output.out
    assert "Traceback" not in output.out + output.err


def _stub_check(monkeypatch, result):
    from finnish_cli import engine

    monkeypatch.setattr(engine, "check_installed_model", lambda language, model: result)
    return engine


def test_answer_file_mismatch_is_a_prominent_warning(monkeypatch, capsys):
    from finnish_core.model import ModelCheck

    check = ModelCheck("mismatch", "fin", None, missing=("analyser",))
    notice = _stub_check(monkeypatch, check).model_notice("fin")
    assert notice.level == "warning"

    application.show_model_notice(*notice)
    assert "Model check failed" in capsys.readouterr().out


def test_drift_in_unused_files_is_a_quiet_note(monkeypatch, capsys):
    from finnish_core.model import ModelCheck

    check = ModelCheck("drift", "fin", None, unexpected=("cg3",))
    notice = _stub_check(monkeypatch, check).model_notice("fin")
    assert notice.level == "note"
    assert "cg3" in notice.message

    application.show_model_notice(*notice)
    out = capsys.readouterr().out
    assert "Model check failed" not in out
    assert "unaffected" in out


def test_model_notice_survives_a_failing_check(monkeypatch):
    from finnish_cli import engine

    def broken(language, model):
        raise OSError("permission denied")

    monkeypatch.setattr(engine, "check_installed_model", broken)
    notice = engine.model_notice("fin")
    assert notice.level == "warning"
    assert "permission denied" in notice.message


def test_model_notice_is_quiet_when_the_model_matches(monkeypatch):
    from finnish_core.model import ModelCheck

    engine = _stub_check(monkeypatch, ModelCheck("ok", "fin", None))
    assert engine.model_notice("fin") is None


def test_mismatch_warning_says_what_to_do(monkeypatch):
    from finnish_core.model import FileMismatch, ModelCheck

    changed = (FileMismatch("analyser", 1, 1, "a", "b"),)
    check = ModelCheck("mismatch", "fin", None, changed=changed)
    message = _stub_check(monkeypatch, check).model_notice("fin").message
    assert "finnish-drill model reinstall" in message
    assert "still fails after a fresh reinstall" in message
    assert "Update" in message
    assert "changed: analyser" in message


def test_model_check_command(monkeypatch, capsys):
    from finnish_cli.cli import main
    from finnish_core.model import ModelCheck

    _stub_check(monkeypatch, ModelCheck("ok", "fin", None))
    assert main(["model", "check"]) == 0
    assert "tested with" in capsys.readouterr().out

    check = ModelCheck("mismatch", "fin", None, missing=("analyser",))
    _stub_check(monkeypatch, check)
    assert main(["model", "check"]) == 1
    assert "finnish-drill model reinstall" in capsys.readouterr().err


def test_model_reinstall_command(monkeypatch, capsys):
    from finnish_cli import engine
    from finnish_cli.cli import main
    from finnish_core.model import ModelCheck

    calls = []

    def fake_reinstall(language, model):
        calls.append((language, model))
        return ModelCheck("ok", language, None)

    monkeypatch.setattr(engine, "reinstall_model", fake_reinstall)
    assert main(["model", "reinstall"]) == 0
    assert calls == [("fin", engine.ADAPTER)]
    assert "Reinstalling" in capsys.readouterr().out


# --- refusing a model that fails the manifest check (#69) --------------------


@pytest.fixture
def real_engine(monkeypatch):
    """The real engine module, with no download and a fresh verification cache."""
    from finnish_cli import engine

    monkeypatch.setattr(engine, "_verified", set())
    monkeypatch.setattr(engine, "ensure_model_downloaded", lambda language: False)
    return engine


def _stub_startup(monkeypatch):
    """Stub the vocabulary and the menu; return the list of menu runs."""
    from finnish_cli import store
    from finnish_cli.ui import menu

    runs = []
    monkeypatch.setattr(store, "load_active_vocab", lambda: ([1], [2]))
    monkeypatch.setattr(menu, "run_menu", lambda: runs.append(True))
    return runs


def test_startup_refuses_a_model_whose_answer_files_mismatch(
    real_engine, monkeypatch, capsys
):
    from finnish_core.model import FileMismatch, ModelCheck

    changed = (FileMismatch("generator-norm", 1, 1, "a", "b"),)
    check = ModelCheck("mismatch", "fin", None, changed=changed)
    monkeypatch.setattr(real_engine, "check_installed_model", lambda _l, _m: check)
    runs = _stub_startup(monkeypatch)

    assert application.main() == 1

    out = capsys.readouterr().out
    assert runs == []
    assert "Model check failed" in out
    assert "won't use it" in out
    assert "finnish-drill model reinstall" in out
    assert "changed: generator-norm" in out


def test_startup_refuses_when_the_check_itself_fails(real_engine, monkeypatch, capsys):
    def broken(language, model):
        raise OSError("permission denied")

    monkeypatch.setattr(real_engine, "check_installed_model", broken)
    runs = _stub_startup(monkeypatch)

    assert application.main() == 1
    assert runs == []
    assert "permission denied" in capsys.readouterr().out


def test_startup_runs_the_drill_with_a_verified_model(real_engine, monkeypatch):
    from finnish_core.model import ModelCheck

    monkeypatch.setattr(
        real_engine,
        "check_installed_model",
        lambda _l, _m: ModelCheck("ok", "fin", None),
    )
    runs = _stub_startup(monkeypatch)

    assert not application.main()
    assert runs == [True]


def test_startup_runs_the_drill_when_only_unused_files_drift(
    real_engine, monkeypatch, capsys
):
    from finnish_core.model import ModelCheck

    check = ModelCheck("drift", "fin", None, unexpected=("cg3",))
    monkeypatch.setattr(real_engine, "check_installed_model", lambda _l, _m: check)
    runs = _stub_startup(monkeypatch)

    assert not application.main()
    assert runs == [True]
    assert "unaffected" in capsys.readouterr().out


def test_a_verified_model_is_not_hashed_again(real_engine, monkeypatch):
    from finnish_core.model import ModelCheck

    calls = []

    def check(language, model):
        calls.append(language)
        return ModelCheck("ok", language, None)

    monkeypatch.setattr(real_engine, "check_installed_model", check)
    real_engine.require_verified_model("fin")
    real_engine.require_verified_model("fin")
    assert calls == ["fin"]


class _InstalledApi:
    """A uralicNLP stand-in whose model is installed (no download)."""

    def is_language_installed(self, language):
        return True


def test_import_refuses_a_model_whose_answer_files_mismatch(real_engine, monkeypatch):
    from finnish_core.model import ModelCheck
    from finnish_core.morphology import UralicNlpAdapter

    from finnish_cli.sources import analyze_vocabulary_source

    check = ModelCheck("mismatch", "fin", None, missing=("analyser",))
    monkeypatch.setattr(real_engine, "check_installed_model", lambda _l, _m: check)

    with pytest.raises(real_engine.ModelRejected, match="model reinstall"):
        analyze_vocabulary_source(
            b"talo\thouse\n", name="x", morphology=UralicNlpAdapter(_InstalledApi())
        )


def test_vocab_import_reports_a_rejected_model(real_engine, monkeypatch, capsys):
    from finnish_core.model import ModelCheck
    from finnish_core.morphology import UralicNlpAdapter

    from finnish_cli import sources
    from finnish_cli.cli import main

    check = ModelCheck("mismatch", "fin", None, missing=("analyser",))
    monkeypatch.setattr(real_engine, "check_installed_model", lambda _l, _m: check)
    monkeypatch.setattr(sources, "read_source", lambda source: b"talo\thouse\n")

    class Installed(UralicNlpAdapter):
        def __init__(self):
            super().__init__(_InstalledApi())

    monkeypatch.setattr("finnish_core.morphology.UralicNlpAdapter", Installed)

    assert main(["vocab", "import", "lesson", "words.csv", "--yes"]) == 2
    err = capsys.readouterr().err
    assert "finnish-drill model reinstall" in err
    assert "network connection" not in err
