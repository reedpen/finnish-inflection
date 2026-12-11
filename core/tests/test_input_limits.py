"""Limits on what user word lists may send to the model, and input cleaning."""

import pytest

from finnish_core.importer import (
    MAX_CELL_LENGTH,
    analyze_vocabulary,
    import_vocabulary,
    parse_rows,
)
from finnish_core.vocab import (
    MAX_WORD_LENGTH,
    VocabularyError,
    clean_text,
    is_known_word,
    is_valid_lemma,
    word_readings,
)


class RecordingMorphology:
    """Knows "talo"; records every string it is asked to analyze."""

    def __init__(self):
        self.analyzed: list[str] = []

    def is_language_installed(self, language):
        return True

    def download(self, language):
        raise AssertionError("tests must not download the model")

    def analyze(self, word, language):
        self.analyzed.append(word)
        return [("talo+N+Sg+Nom", 0.0)] if word == "talo" else []

    def lemmatize(self, word, language):
        return []

    def generate(self, query, language):
        return [(query, 0.0)] if query.startswith("talo+") else []


LONG_WORD = "a" * (MAX_WORD_LENGTH + 1)


@pytest.mark.parametrize(
    "line",
    [
        f"{LONG_WORD}\thouse",
        f"talo\t{LONG_WORD}",
        f"talo\tthe {LONG_WORD} thing",
        f"{LONG_WORD},house",
        "talo\t" + "big " * (MAX_CELL_LENGTH // 4 + 1),
    ],
)
def test_a_list_with_an_overlong_word_or_value_is_refused_before_analysis(line):
    morphology = RecordingMorphology()
    text = f"talo\thouse\n{line}\n"

    with pytest.raises(VocabularyError, match="^line 2: .* over"):
        parse_rows(text)
    with pytest.raises(VocabularyError, match="^line 2: .* over"):
        analyze_vocabulary(text.encode(), morphology, name="x")
    assert morphology.analyzed == []


def test_the_longest_allowed_word_and_value_are_accepted():
    word = "a" * MAX_WORD_LENGTH
    gloss = ("big " * MAX_CELL_LENGTH)[:MAX_CELL_LENGTH].strip()

    rows, problems = parse_rows(f"{word}\t{gloss}\n")

    assert rows == [(word, gloss)] and problems == []


def test_a_long_finnish_phrase_is_a_problem_row_and_never_analyzed():
    morphology = RecordingMorphology()
    phrase = " ".join(["talo"] * 20)  # every word is short, the value is not
    text = f"talo\thouse\n{phrase}\thouses\n"

    preview = analyze_vocabulary(text.encode(), morphology, name="x", finnish_column=0)

    assert [item["fin"] for item in preview.accepted] == ["talo"]
    [problem] = preview.rejected
    assert problem["reason"] == (
        f"line 2: the Finnish is over {MAX_WORD_LENGTH} characters"
    )
    assert phrase not in morphology.analyzed
    assert all(len(word) <= MAX_WORD_LENGTH for word in morphology.analyzed)


def test_overlong_words_are_never_sent_to_the_model():
    morphology = RecordingMorphology()

    assert word_readings(LONG_WORD, morphology) == []
    assert is_known_word(LONG_WORD, morphology) is False
    assert morphology.analyzed == []


# --- cleaning ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("talo", "talo"),
        ("talo\x00", "talo"),
        ("ta‮lo", "talo"),  # right-to-left override
        ("⁦talo⁩", "talo"),  # bidi isolate
        ("ta​lo﻿", "talo"),  # zero-width space, BOM
        ("\x85my\x9bset", " myset"),  # C1 controls: NEL is a line break
        ("my\r\nset", "my  set"),
        ("päivä", "päivä"),  # decomposed, as macOS writes it
    ],
)
def test_clean_text_drops_control_and_format_characters(raw, clean):
    assert clean_text(raw) == clean


def test_cells_are_cleaned_when_read():
    rows, _ = parse_rows("ta‮lo\x00;hou​se\npäivä;day\n")

    assert rows == [("talo", "house"), ("päivä", "day")]


# --- override lemmas -----------------------------------------------------------


@pytest.mark.parametrize("lemma", ["talo", "linja-auto", "vaa'an", "olla olemassa"])
def test_ordinary_lemmas_are_valid(lemma):
    assert is_valid_lemma(lemma)


@pytest.mark.parametrize(
    "lemma",
    [
        "",
        "talo+N+Pl+Gen",
        "kissa#talo",
        "talo<x>",
        "talo>",
        "-talo",
        "1talo",
        "talo-",
        "a" * (MAX_WORD_LENGTH + 1),
        "ta\x00lo",
    ],
)
def test_lemmas_with_transducer_syntax_are_invalid(lemma):
    assert not is_valid_lemma(lemma)


def test_an_override_with_an_invalid_lemma_is_refused():
    with pytest.raises(VocabularyError, match="invalid lemma"):
        import_vocabulary(
            b"kuusi\tspruce\n",
            analyzer=lambda *_: ("?", ""),
            overrides={"kuusi": {"pos": "N", "lemma": "talo+N+Pl+Gen#x"}},
            name="x",
        )
