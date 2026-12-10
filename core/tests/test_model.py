"""Hermetic tests for the model manifest verifier (fake files, no real model)."""

import hashlib
import json

import pytest
from finnish_core import model


def _fake_model(tmp_path, files=None):
    folder = tmp_path / "fin"
    folder.mkdir()
    for name, data in (files or FILES).items():
        (folder / name).write_bytes(data)
    return folder


def _manifest_for(files):
    return {
        "languages": {
            "fin": {
                "files": {
                    name: {
                        "size": len(data),
                        "sha256": hashlib.sha256(data).hexdigest(),
                    }
                    for name, data in files.items()
                }
            }
        }
    }


# "analyser" decides answers; "generator" (generator-dict-gt-norm) does not.
FILES = {"analyser": b"abc", "generator": b"xyz"}


def test_matching_model_is_ok(tmp_path):
    folder = _fake_model(tmp_path, FILES)
    result = model.verify_model(folder, "fin", _manifest_for(FILES))
    assert result.ok
    assert result.status == "ok"
    assert "matches" in result.summary()


def test_changed_content_with_same_size_is_a_mismatch(tmp_path):
    folder = _fake_model(tmp_path, {"analyser": b"abd", "generator": b"xyz"})
    result = model.verify_model(folder, "fin", _manifest_for(FILES))
    assert not result.ok
    assert result.status == "mismatch"
    assert [m.name for m in result.changed] == ["analyser"]
    assert result.changed[0].actual_sha256 == hashlib.sha256(b"abd").hexdigest()
    assert "changed: analyser" in result.summary()


def test_changed_size_is_a_mismatch(tmp_path):
    folder = _fake_model(tmp_path, {"analyser": b"abcd", "generator": b"xyz"})
    result = model.verify_model(folder, "fin", _manifest_for(FILES))
    assert [m.name for m in result.changed] == ["analyser"]
    assert result.changed[0].actual_size == 4


def test_answer_files_are_the_ones_uralicnlp_loads_for_our_calls():
    assert model.ANSWER_FILES == {"analyser", "generator-norm", "metadata.json"}
    assert model.ANSWER_FILES <= set(model.load_manifest()["languages"]["fin"]["files"])


def test_missing_answer_file_is_a_mismatch(tmp_path):
    folder = _fake_model(tmp_path, {"generator": b"xyz"})
    result = model.verify_model(folder, "fin", _manifest_for(FILES))
    assert result.status == "mismatch"
    assert result.affects_answers
    assert result.missing == ("analyser",)


def test_other_files_changing_is_only_drift(tmp_path):
    folder = _fake_model(tmp_path, {"analyser": b"abc", "generator": b"xyw"})
    result = model.verify_model(folder, "fin", _manifest_for(FILES))
    assert result.status == "drift"
    assert not result.ok
    assert not result.affects_answers
    assert "changed: generator" in result.summary()
    assert "unaffected" in result.summary()


def test_missing_and_unexpected_other_files_are_drift(tmp_path):
    folder = _fake_model(tmp_path, {"analyser": b"abc", "cg3": b"new"})
    result = model.verify_model(folder, "fin", _manifest_for(FILES))
    assert result.status == "drift"
    assert result.missing == ("generator",)
    assert result.unexpected == ("cg3",)
    assert "missing: generator" in result.summary()
    assert "unexpected: cg3" in result.summary()


def test_subfolders_are_ignored(tmp_path):
    folder = _fake_model(tmp_path, FILES)
    (folder / "__pycache__").mkdir()
    assert model.verify_model(folder, "fin", _manifest_for(FILES)).ok


def test_absent_model_is_not_installed(tmp_path):
    result = model.verify_model(tmp_path / "nope", "fin", _manifest_for(FILES))
    assert result.status == "not_installed"
    assert model.verify_model(None, "fin", _manifest_for(FILES)).status == (
        "not_installed"
    )


def test_language_missing_from_manifest(tmp_path):
    folder = _fake_model(tmp_path, FILES)
    result = model.verify_model(folder, "sme", _manifest_for(FILES))
    assert result.status == "no_manifest"
    assert not result.ok


def test_build_manifest_round_trips(tmp_path):
    folder = _fake_model(tmp_path, FILES)
    other = {"languages": {"sme": {"files": {}}}, "note": "kept"}
    manifest = model.build_manifest(
        model.read_digests(folder), "fin", other, uralicnlp="2.1.0", source="http://x/"
    )
    assert manifest["note"] == "kept"
    assert manifest["languages"]["fin"]["source"] == "http://x/"
    assert "sme" in manifest["languages"]
    assert (
        manifest["languages"]["fin"]["files"]
        == _manifest_for(FILES)["languages"]["fin"]["files"]
    )
    assert model.verify_model(folder, "fin", manifest).ok


def _digests(files):
    return {
        name: model.FileDigest(len(data), hashlib.sha256(data).hexdigest())
        for name, data in files.items()
    }


def test_compare_model_is_pure():
    manifest = _manifest_for(FILES)
    assert model.compare_model(_digests(FILES), manifest, "fin").ok
    changed = model.compare_model(
        _digests({"analyser": b"abd", "generator": b"xyz"}), manifest, "fin"
    )
    assert [m.name for m in changed.changed] == ["analyser"]
    assert model.compare_model(None, manifest, "fin").status == "not_installed"
    assert model.compare_model({}, {}, "fin").status == "no_manifest"


def test_check_installed_model_asks_the_adapter_where_the_model_is(tmp_path):
    folder = _fake_model(tmp_path, FILES)

    class Installed:
        def model_dir(self, language):
            assert language == "fin"
            return folder

    # Uses the checked-in manifest, which the fake files don't match.
    result = model.check_installed_model("fin", Installed())
    assert result.model_dir == folder
    assert result.status == "mismatch"


def test_adapter_locates_the_model_through_uralicnlp(tmp_path):
    from finnish_core.morphology import UralicNlpAdapter

    class FakeApi:
        download_server_url = "http://models.example/nightly/"

        def _Cg3__where_models(self, language, safe=False):
            return str(tmp_path) if language == "fin" else None

    adapter = UralicNlpAdapter(FakeApi())
    assert adapter.model_dir("fin") == tmp_path
    assert adapter.model_dir("sme") is None
    assert adapter.model_source("fin") == "http://models.example/nightly/fin/"


def test_checked_in_manifest_is_well_formed():
    manifest = model.load_manifest()
    files = manifest["languages"]["fin"]["files"]
    assert files, "the manifest must list the Finnish model files"
    for entry in files.values():
        assert isinstance(entry["size"], int) and entry["size"] > 0
        assert len(entry["sha256"]) == 64
        int(entry["sha256"], 16)


def test_cli_write_then_check(tmp_path, capsys):
    folder = _fake_model(tmp_path, FILES)
    manifest = tmp_path / "manifest.json"
    common = ["--model-dir", str(folder), "--manifest", str(manifest)]

    assert model.main(["--write", *common]) == 0
    assert set(json.loads(manifest.read_text())["languages"]["fin"]["files"]) == {
        "analyser",
        "generator",
    }
    assert model.main(["--check", *common]) == 0

    (folder / "generator").write_bytes(b"xyw")
    assert model.main(["--check", *common]) == 0  # drift: a note only
    assert "changed: generator" in capsys.readouterr().out
    assert model.main(["--check", "--strict", *common]) == 1
    capsys.readouterr()

    (folder / "analyser").write_bytes(b"abd")
    assert model.main(["--check", *common]) == 1
    err = capsys.readouterr().err
    assert "changed: analyser, generator" in err
    assert "--write" in err


def test_cli_check_without_model(tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(_manifest_for(FILES)))
    args = ["--check", "--model-dir", str(tmp_path / "nope"), "--manifest"]
    assert model.main([*args, str(manifest)]) == 2


def test_cli_requires_an_action():
    with pytest.raises(SystemExit):
        model.main([])


def test_download_restores_https_certificate_checks():
    import ssl

    from finnish_core.morphology import UralicNlpAdapter

    class InsecureApi:
        def download(self, language):
            ssl._create_default_https_context = ssl._create_unverified_context
            return "done"

    original = ssl._create_default_https_context
    try:
        assert UralicNlpAdapter(InsecureApi()).download("fin") == "done"
        assert ssl._create_default_https_context is original
    finally:
        ssl._create_default_https_context = original


def test_reinstall_uninstalls_downloads_then_checks(tmp_path, monkeypatch):
    folder = tmp_path / "fin"
    calls = []

    class Model:
        def model_dir(self, language):
            return folder if folder.exists() else None

        def uninstall(self, language):
            calls.append("uninstall")

        def download(self, language):
            calls.append("download")
            _fake_model(tmp_path, FILES)

    monkeypatch.setattr(model, "load_manifest", lambda: _manifest_for(FILES))
    result = model.reinstall_model("fin", Model())
    assert calls == ["uninstall", "download"]
    assert result.ok


def test_mismatch_summary_names_the_reinstall_command(tmp_path):
    folder = _fake_model(tmp_path, {"generator": b"xyz"})
    summary = model.verify_model(folder, "fin", _manifest_for(FILES)).summary()
    assert "--reinstall" in summary
    assert "nightly" in summary
