"""The terminal app's single inflection engine, backed by the real model."""

from typing import Literal, NamedTuple

from finnish_core.model import ModelCheck, check_installed_model, reinstall_model
from finnish_core.morphology import InflectionEngine, UralicNlpAdapter
from finnish_core.vocab import VocabularyError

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


class ModelRejected(VocabularyError):
    """The installed model failed the manifest check, so the app won't use it.

    A :class:`VocabularyError`, so vocabulary commands report it as is instead
    of as a network or disk problem.
    """


def _mismatch_message(details: str) -> str:
    return (
        "The Finnish language model on this computer is not the one this version "
        "of finnish-drill was tested with, so finnish-drill won't use it: its "
        "answers could be wrong, and the files may have been changed or "
        "corrupted on the way.\n\n"
        "To fix it, reinstall the model (about 370 MB), preferably on a network "
        "you trust, since the model is downloaded over plain HTTP:\n\n"
        f"    {REINSTALL_COMMAND}\n\n"
        "If the check still fails after a fresh reinstall, the model published "
        "online has changed since this version was released. Update "
        "finnish-drill, or wait for a new release.\n\n"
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
    _verified.discard(language)
    return _notice(reinstall_model(language, ADAPTER))


def model_notice(language: str = "fin") -> ModelNotice | None:
    """Check the installed model; None if it is exactly the tested one.

    A ``"warning"`` means answers may differ from the tested ones (or the check
    itself failed); a ``"note"`` means only files the app doesn't use differ.
    Never raises.
    """
    try:
        return check_model_now(language)
    except Exception as exc:  # noqa: BLE001 - reported as a warning instead
        return ModelNotice(
            "warning", _mismatch_message(f"the check itself failed: {exc}")
        )


# Languages whose installed model passed require_verified_model() in this
# process, so a vocabulary import doesn't hash the 370 MB model again.
_verified: set[str] = set()


def require_verified_model(language: str = "fin") -> ModelNotice | None:
    """Check the installed model and refuse to go on if its answer files fail.

    Raises :class:`ModelRejected` (with what to do) when a file that decides
    answers is missing or changed, or when the model can't be checked at all.
    Returns a ``"note"`` notice for drift in unused files, else None.
    """
    if language in _verified:
        return None
    notice = model_notice(language)
    if notice is not None and notice.level == "warning":
        raise ModelRejected(notice.message)
    _verified.add(language)
    return notice
