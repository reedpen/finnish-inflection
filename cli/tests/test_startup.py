import sys
import types

from finnish_cli import app as application


def test_startup_failure_is_actionable_without_a_traceback(monkeypatch, capsys):
    data_module = types.ModuleType("finnish_cli.store")
    data_module.load_active_vocab = lambda: (_ for _ in ()).throw(OSError("disk full"))
    engine_module = types.ModuleType("finnish_cli.engine")
    engine_module.ensure_model_downloaded = lambda language: None
    engine_module.model_notice = lambda language: None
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
    assert "still appears after a fresh reinstall" in message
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
