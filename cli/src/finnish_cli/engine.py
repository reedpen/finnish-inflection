"""The terminal app's single inflection engine, backed by the real model."""

from typing import Literal, NamedTuple

from finnish_core.model import ModelCheck, check_installed_model, reinstall_model
from finnish_core.morphology import InflectionEngine, UralicNlpAdapter

ADAPTER = UralicNlpAdapter()
ENGINE = InflectionEngine(ADAPTER)


def announce_download(language: str) -> None:
    print(
        f"Downloading the {language} model for UralicNLP. This may take a few minutes…"
    )


def ensure_model_downloaded(language: str = "fin") -> bool:
    return ENGINE.ensure_model_downloaded(language, on_download=announce_download)


class ModelNotice(NamedTuple):
    """Something to tell the learner about the installed model."""

    level: Literal["warning", "note"]
    message: str


REINSTALL_COMMAND = "finnish-drill model reinstall"


def _mismatch_message(details: str) -> str:
    return (
        "The Finnish language model on this computer is not the one this version "
        "of finnish-drill was tested with, so some answers may be marked right or "
        "wrong differently than they should be.\n\n"
        "To fix it, reinstall the model (about 370 MB):\n\n"
        f"    {REINSTALL_COMMAND}\n\n"
        "If this warning still appears after a fresh reinstall, the model "
        "published online has changed since this version was released. Update "
        "finnish-drill, or wait for a new release; until then, some answers may "
        "differ.\n\n"
        f"Details: {details}"
    )


def _notice(result: ModelCheck) -> ModelNotice | None:
    if result.ok:
        return None
    if result.affects_answers:
        details = result.differences() or "the model is not installed"
        return ModelNotice("warning", _mismatch_message(details))
    return ModelNotice(
        "note",
        "Note: the Finnish model differs from the tested one only in files "
        f"finnish-drill doesn't use ({result.differences() or result.status}). "
        "Answers are unaffected.",
    )


def check_model_now(language: str = "fin") -> ModelNotice | None:
    """Like :func:`model_notice`, but let errors propagate (for `model check`)."""
    return _notice(check_installed_model(language, ADAPTER))


def reinstall_model_now(language: str = "fin") -> ModelNotice | None:
    """Delete and download the model again, then check the fresh copy."""
    return _notice(reinstall_model(language, ADAPTER))


def model_notice(language: str = "fin") -> ModelNotice | None:
    """Check the installed model; None if it is exactly the tested one.

    A ``"warning"`` means answers may differ from the tested ones; a ``"note"``
    means only files the app doesn't use differ. Never raises: a model we
    cannot verify is reported, not fatal.
    """
    try:
        return check_model_now(language)
    except Exception as exc:  # noqa: BLE001 - a check must not stop the drill
        return ModelNotice(
            "warning", _mismatch_message(f"the check itself failed: {exc}")
        )
