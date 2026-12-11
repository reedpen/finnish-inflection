"""Inflection services backed by an injectable morphology adapter."""

import logging
import ssl
import threading
from collections import OrderedDict
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

from finnish_core.forms import get_noun_tag, get_participle_tag, get_verb_tag

log = logging.getLogger(__name__)


class MorphologyAdapter(Protocol):
    """The external morphology operations used by the application."""

    def is_language_installed(self, language: str) -> bool: ...

    def download(self, language: str) -> Any: ...

    def generate(self, query: str, language: str) -> list[tuple[Any, ...]]: ...

    def analyze(self, word: str, language: str) -> list[tuple[Any, ...]]: ...

    def lemmatize(self, word: str, language: str) -> list[str]: ...


CACHE_SIZE = 10_000
"""Analyses (and, separately, generated forms) a :class:`UralicNlpAdapter` keeps."""


class BoundedCache:
    """A thread-safe least-recently-used map holding at most ``maxsize`` items."""

    def __init__(self, maxsize: int) -> None:
        self.maxsize = maxsize
        self._items: OrderedDict[Any, Any] = OrderedDict()
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._items)

    def get(self, key: Any) -> Any | None:
        with self._lock:
            value = self._items.get(key)
            if value is not None:
                self._items.move_to_end(key)
            return value

    def put(self, key: Any, value: Any) -> None:
        with self._lock:
            self._items[key] = value
            self._items.move_to_end(key)
            while len(self._items) > self.maxsize:
                self._items.popitem(last=False)


class UralicNlpAdapter:
    """Lazy boundary around :mod:`uralicNLP`'s module-level API.

    Analyses and generated forms are cached here, in bounded LRU caches. The
    transducers' own memo (pyhfst's ``Hfst.mem``, which keeps every string
    ever looked up for the life of the process) is turned off, so a
    long-running server's memory doesn't grow with every word anyone uploads.
    """

    def __init__(self, api: Any | None = None, cache_size: int = CACHE_SIZE) -> None:
        self._configured_api = api
        self._analyses = BoundedCache(cache_size)
        self._generated = BoundedCache(cache_size)

    @property
    def _api(self) -> Any:
        if self._configured_api is None:
            from uralicNLP import uralicApi

            self._configured_api = uralicApi
        return self._configured_api

    def is_language_installed(self, language: str) -> bool:
        return bool(self._api.is_language_installed(language))

    def download(self, language: str) -> Any:
        # uralicNLP's download() swaps in an unverified HTTPS context for the
        # whole process and never restores it; put the original back, so later
        # HTTPS requests (such as the CLI's online vocabulary sets) still check
        # certificates.
        #
        # The download itself is plain HTTP (download_server_url): as of
        # 2026-12 models.uralicnlp.com is GitHub Pages without HTTPS (its
        # certificate is for *.github.io), so an https:// URL can't be
        # verified. Integrity comes from finnish_core.model's manifest check,
        # which front ends must pass before they use the model.
        context_factory = ssl._create_default_https_context
        try:
            return self._api.download(language)
        finally:
            ssl._create_default_https_context = context_factory

    def generate(self, query: str, language: str) -> list[tuple[Any, ...]]:
        return self._cached(self._generated, self._api.generate, query, language)

    def analyze(self, word: str, language: str) -> list[tuple[Any, ...]]:
        return self._cached(self._analyses, self._api.analyze, word, language)

    def _cached(
        self,
        cache: BoundedCache,
        lookup: Callable[[str, str], list[tuple[Any, ...]]],
        query: str,
        language: str,
    ) -> list[tuple[Any, ...]]:
        key = (query, language)
        results = cache.get(key)
        if results is None:
            results = tuple(
                tuple(result) if isinstance(result, list) else result
                for result in lookup(query, language)
            )
            self._forget_transducer_memos()
            cache.put(key, results)
        return list(results)

    def _forget_transducer_memos(self) -> None:
        """Turn off and empty the memo of every transducer uralicNLP loaded."""
        for name in ("analyzer_cache", "generator_cache"):
            loaded = getattr(self._api, name, None)
            if not isinstance(loaded, dict):
                continue
            for transducers in list(loaded.values()):
                if not isinstance(transducers, list):
                    transducers = [transducers]
                for transducer in transducers:
                    memo = getattr(transducer, "mem", None)
                    if isinstance(memo, dict):
                        transducer.cache = False
                        memo.clear()

    def lemmatize(self, word: str, language: str) -> list[str]:
        return self._api.lemmatize(word, language)

    # Model-management operations used by finnish_core.model. They are not
    # part of MorphologyAdapter: only the real model has files to verify.

    def model_dir(self, language: str) -> Path | None:
        """Return the folder uralicNLP loads ``language`` from, or None."""
        # uralicNLP exposes its folder lookup only under this name-mangled
        # alias (used by its own CG3 module). It picks the newer of
        # <site-packages>/uralicNLP/models/<lang> and ~/.uralicnlp/<lang>.
        found = self._api._Cg3__where_models(language, safe=True)
        return Path(found) if found else None

    def model_source(self, language: str) -> str:
        """Return the URL uralicNLP downloads ``language`` from."""
        return f"{self._api.download_server_url}{language}/"

    def uninstall(self, language: str) -> None:
        self._api.uninstall(language)
        # is_language_installed() caches positive answers for the process.
        cache = getattr(self._api, "language_installed_cache", None)
        if isinstance(cache, list) and language in cache:
            cache.remove(language)


class InflectionEngine:
    """Generate Finnish forms through a supplied morphology implementation."""

    def __init__(self, morphology: MorphologyAdapter) -> None:
        self.morphology = morphology

    def ensure_model_downloaded(
        self,
        language: str = "fin",
        on_download: Callable[[str], None] | None = None,
    ) -> bool:
        """Install a missing language model and report whether a download occurred.

        ``on_download`` is called with the language code before a download
        starts, so front ends can tell the user it may take a few minutes.
        """
        if self.morphology.is_language_installed(language):
            return False
        if on_download is not None:
            on_download(language)
        self.morphology.download(language)
        return True

    @lru_cache(maxsize=4096)
    def _cached_generate(self, query: str, language: str) -> tuple[str, ...]:
        """Run and cache one transducer query."""
        try:
            results = self.morphology.generate(query, language)
            return tuple(str(result[0]).split("@")[0] for result in results)
        except Exception:
            log.warning("could not generate %s", query, exc_info=True)
            return ()

    def generate_inflection(
        self, base_word: str, full_tag: str, language: str = "fin"
    ) -> list[str]:
        """Return all generated forms for a lemma and complete Omorfi tag."""
        return list(self._cached_generate(f"{base_word}{full_tag}", language))

    def inflect_noun(
        self, base_word: str, case: str, number: str, pos: str = "N"
    ) -> list[str]:
        """Generate forms for a noun or adjective."""
        return self.generate_inflection(base_word, get_noun_tag(case, number, pos))

    def inflect_verb(self, base_word: str, tense_mood: str, person: str) -> list[str]:
        """Generate finite forms for a verb."""
        return self.generate_inflection(base_word, get_verb_tag(tense_mood, person))

    def inflect_participle(
        self, base_word: str, participle: str, case: str, number: str
    ) -> list[str]:
        """Generate declined participle forms."""
        tag = get_participle_tag(participle, case, number)
        return self.generate_inflection(base_word, tag)
