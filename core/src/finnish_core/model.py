"""Verify the installed UralicNLP Finnish model against a checked-in manifest.

Which answers count as right depends on the Omorfi model that uralicNLP
downloads at runtime. uralicNLP fetches it from an unversioned "nightly"
URL (``http://models.uralicnlp.com/nightly/<lang>/``) with no checksum, so
the model can change upstream with no change here. ``model_manifest.json``
records the name, size and SHA-256 of every file we tested against.

:func:`compare_model` is the pure comparison (digests vs manifest -> result).
The rest of this module is the one documented, opt-in exception to the core's
"no I/O" rule: it reads and hashes the installed model files, reads and writes
the manifest, and has a command-line entry point. Where the model lives comes
from the morphology adapter (:meth:`UralicNlpAdapter.model_dir`). Front ends
decide what to do with the result: the CLI refuses a model whose
:data:`ANSWER_FILES` don't match (``affects_answers``), since uralicNLP
downloads it over plain HTTP with no checksum of its own.

Command line::

    python -m finnish_core.model --check   # exit 1 on mismatch, 2 if missing
    python -m finnish_core.model --check --strict   # also exit 1 on drift
    python -m finnish_core.model --reinstall   # delete, download again, check
    python -m finnish_core.model --write   # deliberately accept the installed model
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, Protocol

MANIFEST_PATH = Path(__file__).with_name("model_manifest.json")
DEFAULT_LANGUAGE = "fin"
_CHUNK = 1 << 20

#: The model files that decide answers. The core only calls generate(),
#: analyze() and lemmatize() with uralicNLP 2.1's defaults (see uralicApi.py):
#: generate() uses descriptive=False, dictionary_forms=False -> "generator-norm";
#: analyze() and lemmatize() use descriptive=True -> "analyser"; and every
#: transducer load reads "metadata.json" to decide how to read the file. The
#: rest (the other transducers, the neural .pt models, the CG disambiguator,
#: dictionary.json) are never loaded by the app, so a change there is a note,
#: not a mismatch. Re-check this list when bounding uralicNLP to a new version.
ANSWER_FILES = frozenset({"analyser", "generator-norm", "metadata.json"})


@dataclass(frozen=True)
class FileMismatch:
    name: str
    expected_size: int
    actual_size: int
    expected_sha256: str
    actual_sha256: str


@dataclass(frozen=True)
class ModelCheck:
    """The result of comparing an installed model with the manifest.

    ``status`` is one of:

    - ``"ok"``: every file matches the manifest, and there are no others;
    - ``"mismatch"``: a file in :data:`ANSWER_FILES` is missing or changed,
      so answers may differ from the tested ones;
    - ``"drift"``: only other files differ (missing, changed or unexpected);
      answers are unaffected, but upstream has changed something;
    - ``"not_installed"``: no model folder was found;
    - ``"no_manifest"``: the manifest has no entry for this language.
    """

    status: str
    language: str
    model_dir: Path | None
    missing: tuple[str, ...] = ()
    unexpected: tuple[str, ...] = ()
    changed: tuple[FileMismatch, ...] = field(default=())

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    @property
    def affects_answers(self) -> bool:
        """True if answers may differ from the tested ones."""
        return self.status in ("mismatch", "not_installed")

    def differences(self) -> str:
        """``changed: a; missing: b; unexpected: c`` (empty if none)."""
        parts = []
        if self.changed:
            parts.append("changed: " + ", ".join(m.name for m in self.changed))
        if self.missing:
            parts.append("missing: " + ", ".join(self.missing))
        if self.unexpected:
            parts.append("unexpected: " + ", ".join(self.unexpected))
        return "; ".join(parts)

    def summary(self) -> str:
        """One human-readable paragraph describing the result."""
        where = f" in {self.model_dir}" if self.model_dir else ""
        if self.status == "ok":
            return f"The {self.language} model{where} matches the manifest."
        if self.status == "not_installed":
            return f"The {self.language} model is not installed."
        if self.status == "no_manifest":
            return f"The model manifest has no entry for {self.language!r}."
        if self.status == "drift":
            return (
                f"The {self.language} model{where} differs from the manifest only "
                f"in files the app does not use ({self.differences()}). Answers "
                "are unaffected."
            )
        return (
            f"The {self.language} model{where} does not match the tested model "
            f"({self.differences()}). Generated answers may differ from the tested "
            "ones. Reinstall it with `python -m finnish_core.model --reinstall`. "
            "If a fresh reinstall still mismatches, the upstream nightly model has "
            "changed: update the app, or (maintainers) re-run the integration tests "
            "and record it with `python -m finnish_core.model --write`."
        )


# --- pure comparison ---------------------------------------------------------


@dataclass(frozen=True)
class FileDigest:
    size: int
    sha256: str


def compare_model(
    found: Mapping[str, FileDigest] | None,
    manifest: Mapping[str, Any],
    language: str = DEFAULT_LANGUAGE,
    model_dir: Path | None = None,
) -> ModelCheck:
    """Compare digests of installed files (None if not installed) with a manifest.

    Pure: no file access. ``model_dir`` is only carried into the result.
    """
    entry = manifest.get("languages", {}).get(language)
    if entry is None:
        return ModelCheck("no_manifest", language, model_dir)
    if found is None:
        return ModelCheck("not_installed", language, model_dir)

    expected: Mapping[str, Mapping[str, Any]] = entry["files"]
    missing = tuple(sorted(set(expected) - set(found)))
    unexpected = tuple(sorted(set(found) - set(expected)))
    changed = tuple(
        FileMismatch(
            name,
            expected[name]["size"],
            found[name].size,
            expected[name]["sha256"],
            found[name].sha256,
        )
        for name in sorted(set(expected) & set(found))
        if (found[name].size, found[name].sha256)
        != (expected[name]["size"], expected[name]["sha256"])
    )
    if {m.name for m in changed} & ANSWER_FILES or set(missing) & ANSWER_FILES:
        status = "mismatch"
    elif missing or unexpected or changed:
        status = "drift"
    else:
        status = "ok"
    return ModelCheck(status, language, model_dir, missing, unexpected, changed)


def build_manifest(
    found: Mapping[str, FileDigest],
    language: str = DEFAULT_LANGUAGE,
    existing: Mapping[str, Any] | None = None,
    *,
    uralicnlp: str = "unknown",
    source: str = "",
) -> dict[str, Any]:
    """Return ``existing`` with the ``language`` entry replaced by ``found``."""
    manifest = dict(existing or {})
    languages = dict(manifest.get("languages", {}))
    languages[language] = {
        "uralicnlp": uralicnlp,
        "source": source,
        "files": {
            name: {"size": digest.size, "sha256": digest.sha256}
            for name, digest in sorted(found.items())
        },
    }
    manifest["languages"] = languages
    return manifest


# --- file access (the opt-in I/O exception in core) ---------------------------


class InstalledModel(Protocol):
    """Where a model lives on disk; :class:`UralicNlpAdapter` implements it."""

    def model_dir(self, language: str) -> Path | None: ...


class ReinstallableModel(InstalledModel, Protocol):
    def uninstall(self, language: str) -> None: ...

    def download(self, language: str) -> object: ...


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def read_digests(model_dir: Path | None) -> dict[str, FileDigest] | None:
    """Hash every file directly in ``model_dir``; None if there is no folder."""
    if model_dir is None or not model_dir.is_dir():
        return None
    return {
        path.name: FileDigest(path.stat().st_size, file_sha256(path))
        for path in sorted(model_dir.iterdir())
        if path.is_file()
    }


def load_manifest(path: Path = MANIFEST_PATH) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def write_manifest(manifest: Mapping[str, Any], path: Path = MANIFEST_PATH) -> None:
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def verify_model(
    model_dir: Path | None,
    language: str = DEFAULT_LANGUAGE,
    manifest: Mapping[str, Any] | None = None,
) -> ModelCheck:
    """Hash the files in ``model_dir`` and compare them with the manifest."""
    manifest = load_manifest() if manifest is None else manifest
    return compare_model(read_digests(model_dir), manifest, language, model_dir)


def check_installed_model(
    language: str = DEFAULT_LANGUAGE, model: InstalledModel | None = None
) -> ModelCheck:
    """Verify the model the morphology adapter would load for ``language``."""
    model = model or _default_adapter()
    return verify_model(model.model_dir(language), language)


def reinstall_model(
    language: str = DEFAULT_LANGUAGE, model: ReinstallableModel | None = None
) -> ModelCheck:
    """Delete and download the model again, then verify the fresh copy."""
    model = model or _default_adapter()
    model.uninstall(language)
    model.download(language)
    return verify_model(model.model_dir(language), language)


def _default_adapter():
    from finnish_core.morphology import UralicNlpAdapter

    return UralicNlpAdapter()


def _uralicnlp_version() -> str:
    try:
        return version("uralicNLP")
    except PackageNotFoundError:
        return "unknown"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m finnish_core.model",
        description="Verify the installed UralicNLP model against the manifest.",
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument(
        "--check", action="store_true", help="verify the installed model"
    )
    action.add_argument(
        "--write",
        action="store_true",
        help="record the installed model as the expected one",
    )
    action.add_argument(
        "--reinstall",
        action="store_true",
        help="delete and download the model again (about 370 MB), then check it",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="with --check, also fail (exit 1) when only unused files differ",
    )
    parser.add_argument("--language", default=DEFAULT_LANGUAGE)
    parser.add_argument(
        "--model-dir",
        type=Path,
        help="model folder (default: the one uralicNLP would load)",
    )
    parser.add_argument("--manifest", type=Path, default=MANIFEST_PATH)
    args = parser.parse_args(argv)

    if args.reinstall:
        if args.model_dir:
            parser.error("--reinstall uses the folder uralicNLP manages")
        print(f"Reinstalling the {args.language} model (about 370 MB)…")
        result = reinstall_model(args.language)
        return _report(result, args.strict)

    adapter = None if args.model_dir else _default_adapter()
    model_dir = args.model_dir or adapter.model_dir(args.language)
    if args.write:
        found = read_digests(model_dir)
        if found is None:
            print(f"No {args.language} model is installed.", file=sys.stderr)
            return 2
        manifest = build_manifest(
            found,
            args.language,
            load_manifest(args.manifest),
            uralicnlp=_uralicnlp_version(),
            source=adapter.model_source(args.language) if adapter else "",
        )
        write_manifest(manifest, args.manifest)
        files = manifest["languages"][args.language]["files"]
        print(f"Wrote {len(files)} files from {model_dir} to {args.manifest}.")
        return 0

    result = verify_model(model_dir, args.language, load_manifest(args.manifest))
    return _report(result, args.strict)


def _report(result: ModelCheck, strict: bool) -> int:
    """Print a check result; return the command's exit code."""
    failed = result.affects_answers or result.status == "no_manifest"
    failed = failed or (strict and result.status == "drift")
    stream = sys.stderr if failed else sys.stdout
    print(result.summary(), file=stream)
    for item in result.changed:
        print(
            f"  {item.name}: expected {item.expected_size} bytes "
            f"sha256 {item.expected_sha256}, found {item.actual_size} bytes "
            f"sha256 {item.actual_sha256}",
            file=stream,
        )
    if not failed:
        return 0
    return 2 if result.status == "not_installed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
