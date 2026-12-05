"""The matching key of a team name (A08 part 2.1). Offline, no network, no database.

Two kinds of data are used and each is marked:
- MADE UP names (the first part). They are invented, prove nothing about the site and only check
  what `name_key` does with them.
- The REAL Flashscore pages (tests/fixtures/flashscore, read only), served by `ReplayFetcher`,
  parsed by `parse_fixtures` and listed by `distinct_teams` (A08 part 1). A test that needs them
  skips with a reason when a page is absent. Variants of the real names are made in the tests by
  transformation (upper case, accents added, extra spaces, other punctuation).
"""

import asyncio
import hashlib
import re
import unicodedata
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from fanfeed.domain.enums import Source
from fanfeed.matching.distinct_teams import DistinctTeam, distinct_teams
from fanfeed.matching.name_key import name_key
from fanfeed.sources.fetch.models import FetchRequest
from fanfeed.sources.flashscore.config import LA_LIGA_KEY, PREMIER_LEAGUE_KEY, build_fixtures_url
from fanfeed.sources.flashscore.fixtures_parser import parse_fixtures
from fanfeed.sources.parsing import ParseResult
from fanfeed.sources.records import FixtureRecord
from fanfeed.sources.replay import ReplayFetcher, ReplaySelection

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "tests" / "fixtures" / "flashscore"

PAGES = {
    PREMIER_LEAGUE_KEY: "fixtures_na_20261129-091451.html",
    LA_LIGA_KEY: "fixtures_na_20261130-202219.html",
}
# SHA-256 of the real pages, as recorded in docs/BUILD_LOG.md and unchanged since.
SAMPLE_SHA256 = {
    PAGES[PREMIER_LEAGUE_KEY]: "4bd8a9876c5075242f9b5beb28593f43acd0ad70502fe7bc953514ebbf895076",
    PAGES[LA_LIGA_KEY]: "a5da13d2c685d1d9ad726adf247d0aa6de4f8b30239c0b33accd544ba446fc74",
}
# The exact rule for a key: lowercase letters a-z and digits, words split by ONE space, no space at
# either end. It is the rule for the real names, which hold only ASCII (A08-1). A key of another
# script would hold other letters, so this rule is checked on the real names only.
REAL_KEY_PATTERN = re.compile(r"[a-z0-9]+(?: [a-z0-9]+)*")


# ---- the rules, on MADE UP names --------------------------------------------------------------


def test_made_up_rule_1_the_form_is_nfkd_so_compatibility_characters_become_plain_text() -> None:
    # Full-width letters, the "fi" ligature and a no-break space are compatibility characters:
    # only NFKD (not NFC or NFD) turns them into plain text.
    assert name_key("\uff26\uff23 Alpha") == "fc alpha"
    assert name_key("\ufb01nal Town") == "final town"
    assert name_key("Alpha\u00a0Town") == "alpha town"


def test_made_up_rule_1_a_precomposed_and_a_decomposed_accent_give_the_same_key() -> None:
    precomposed = "Atl\u00e9tico"
    decomposed = "Atle\u0301tico"
    assert precomposed != decomposed
    assert name_key(precomposed) == name_key(decomposed)
    assert name_key(precomposed) == "atletico"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Atl\u00e9tico", "atletico"),
        ("Ma\u00e1laga", "maalaga"),
        ("\u00d1ublense", "nublense"),
        ("Dep. A Coru\u00f1a", "dep a coruna"),
        ("\u00c5lesund", "alesund"),
        ("Sk\u00f6vde", "skovde"),
        ("\u010cesk\u00e9", "ceske"),
        ("Fenerbah\u00e7e", "fenerbahce"),
    ],
)
def test_made_up_rule_2_accents_are_removed(name: str, expected: str) -> None:
    assert name_key(name) == expected


def test_made_up_rule_3_case_is_folded() -> None:
    assert name_key("REAL MADRID") == "real madrid"
    assert name_key("real madrid") == "real madrid"
    assert name_key("ReAl MaDrId") == "real madrid"


def test_made_up_rule_3_case_folding_does_not_leave_a_dotted_i_behind() -> None:
    # The capital I with a dot folds to "i" plus a combining dot; the second NFKD and the removal
    # of marks must leave a plain "i".
    assert name_key("\u0130stanbul") == "istanbul"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Atl. Madrid", "atl madrid"),
        ("Stoke-on-Trent", "stoke on trent"),
        ("O'Higgins", "o higgins"),
        ("O\u2019Higgins", "o higgins"),
        ("Alpha & Beta", "alpha beta"),
        ("Alpha&Beta", "alpha beta"),
        ("Alpha/Beta", "alpha beta"),
        ("(Alpha) [Beta]", "alpha beta"),
        ("Alpha, Beta; Gamma: Delta", "alpha beta gamma delta"),
    ],
)
def test_made_up_rule_4_punctuation_becomes_spaces(name: str, expected: str) -> None:
    assert name_key(name) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Alpha  Beta", "alpha beta"),
        ("Alpha \t Beta", "alpha beta"),
        ("Alpha\u00a0\u00a0Beta", "alpha beta"),
        ("Alpha\nBeta", "alpha beta"),
        ("Alpha \u00a0\t Beta   Gamma", "alpha beta gamma"),
    ],
)
def test_made_up_rule_5_double_and_mixed_whitespace_collapses_to_one_space(
    name: str, expected: str
) -> None:
    assert name_key(name) == expected


@pytest.mark.parametrize(
    "name",
    [
        "  Alpha Beta",
        "Alpha Beta  ",
        "\t Alpha Beta \n",
        "\u00a0Alpha Beta\u00a0",
        "..Alpha Beta..",
    ],
)
def test_made_up_rule_5_leading_and_trailing_spaces_and_punctuation_are_stripped(
    name: str,
) -> None:
    assert name_key(name) == "alpha beta"


def test_made_up_digits_are_kept() -> None:
    assert name_key("Alpha 04") == "alpha 04"
    assert name_key("1. FC Alpha") == "1 fc alpha"
    assert name_key("Alpha 1899 Hoffenheim") == "alpha 1899 hoffenheim"
    assert name_key("1860 M\u00fcnchen") == "1860 munchen"


@pytest.mark.parametrize("name", ["", " ", "   ", "\t\n", "\u00a0", "...", "-", " & / ' ", "()"])
def test_made_up_rule_6_an_empty_blank_or_letterless_name_gives_the_empty_key(name: str) -> None:
    assert name_key(name) == ""


def test_made_up_a_lone_combining_mark_gives_the_empty_key_and_raises_nothing() -> None:
    assert name_key("\u0301") == ""
    assert name_key(" \u0301 ") == ""


@pytest.mark.parametrize("letter", ["\u00f8", "\u0111", "\u00df", "\u0142", "\u00e6"])
def test_made_up_rule_7_non_decomposing_letters_are_left_as_casefold_gives_them(
    letter: str,
) -> None:
    # The ONE rule: no mapping of our own. The key of such a letter is `str.casefold()` of it.
    # Letters: o with stroke, d with stroke, sharp s, l with stroke, ae.
    assert unicodedata.normalize("NFKD", letter) == letter
    assert name_key(letter) == letter.casefold()
    assert name_key(f"X{letter.upper()}Y") == f"x{letter.upper().casefold()}y"


def test_made_up_rule_7_the_stroked_letters_stay_and_are_not_mapped_to_plain_letters() -> None:
    assert name_key("\u00d8rsted") == "\u00f8rsted"
    assert name_key("Odegaard") != name_key("\u00d8degaard")
    assert name_key("\u0110ur\u0111evac") == "\u0111ur\u0111evac"
    assert name_key("\u0141\u00f3d\u017a") == "\u0142odz"
    assert name_key("\u00c6gir") == "\u00e6gir"


def test_made_up_rule_7_the_sharp_s_is_the_folding_of_the_standard_library_not_ours() -> None:
    assert name_key("Stra\u00dfe") == "strasse"
    assert name_key("Stra\u00dfe") == "Stra\u00dfe".casefold()


def test_made_up_rule_7_any_other_letter_is_left_as_casefold_gives_it() -> None:
    # A letter that is not in the real samples gets no special treatment either.
    assert name_key("\u0131") == "\u0131"
    assert name_key("\u03a3\u03b1\u03c2") == "\u03c3\u03b1\u03c3"
    assert name_key("\u041c\u043e\u0441") == "\u043c\u043e\u0441"


def test_made_up_nothing_is_invented_every_character_of_the_key_comes_from_the_name() -> None:
    name = "Atl. Madrid Club de F\u00fatbol 1903"
    key = name_key(name)
    plain_letters = "".join(
        char for char in unicodedata.normalize("NFKD", name.casefold()) if char.isalnum()
    )
    assert key.replace(" ", "") == plain_letters
    assert len(key) <= len(unicodedata.normalize("NFKD", name))


def test_made_up_no_word_is_removed_or_expanded() -> None:
    assert name_key("FC Alpha") == "fc alpha"
    assert name_key("The Alpha Club") == "the alpha club"
    assert name_key("Atl. Madrid") == "atl madrid"
    assert name_key("Man Utd") == "man utd"
    assert name_key("Alpha") != name_key("Alpha FC")


@pytest.mark.parametrize(
    "name",
    [
        "Atl. Madrid",
        "  Alpha \u00a0 Beta  ",
        "\u00d1ublense & Co.",
        "\u0130stanbul",
        "Stra\u00dfe 04",
        "\uff26\uff23 Alpha",
        "\ufb01nal",
        "...",
        "",
        "\u00d8rsted \u0111 \u0142 \u00e6",
    ],
)
def test_made_up_the_key_of_a_key_is_the_same_key(name: str) -> None:
    key = name_key(name)
    assert name_key(key) == key


def test_made_up_the_key_of_a_key_is_the_same_key_for_every_basic_plane_character() -> None:
    # One pass over every code point of the first plane (not the surrogates), in the middle of a
    # word, so a character that decomposes or folds into something odd is covered.
    for code in range(0x10000):
        if 0xD800 <= code < 0xE000:
            continue
        key = name_key(f"a{chr(code)}b")
        assert name_key(key) == key, hex(code)


def test_made_up_the_input_is_not_modified_and_the_call_is_repeatable() -> None:
    name = "  Atl\u00e9tico  MADRID & Co.  "
    first = name_key(name)
    second = name_key(name)
    assert name == "  Atl\u00e9tico  MADRID & Co.  "
    assert first == second
    assert first == "atletico madrid co"


def test_made_up_the_function_returns_a_new_plain_string() -> None:
    key = name_key("alpha")
    assert type(key) is str
    assert key == "alpha"


# ---- the REAL samples -------------------------------------------------------------------------


def _hash_folder() -> dict[str, str]:
    """SHA-256 of every file in the real samples folder, by file name."""
    if not SAMPLES.is_dir():
        return {}
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(SAMPLES.iterdir())
        if path.is_file()
    }


@pytest.fixture(scope="module", autouse=True)
def _samples_unchanged() -> Iterator[dict[str, str]]:
    """Hash the real samples before and after this module: no test here may change one."""
    before = _hash_folder()
    yield before
    assert _hash_folder() == before


async def _fetch_and_parse() -> dict[str, ParseResult[FixtureRecord]]:
    """Both real pages, served by `ReplayFetcher` and parsed by `parse_fixtures`."""
    results: dict[str, ParseResult[FixtureRecord]] = {}
    for league_key, file_name in PAGES.items():
        url = build_fixtures_url(league_key)
        selection = ReplaySelection(file_name=file_name)
        fetcher = ReplayFetcher(SAMPLES.parent, Source.FLASHSCORE, routes={url: selection})
        raw = await fetcher.fetch(FetchRequest(source=Source.FLASHSCORE, url=url, expect="html"))
        results[league_key] = parse_fixtures(raw, league_key)
    return results


@pytest.fixture(scope="module")
def real_teams() -> tuple[DistinctTeam, ...]:
    """The distinct teams of both real pages, through the A08-1 function."""
    for file_name in PAGES.values():
        if not (SAMPLES / file_name).is_file():
            pytest.skip(f"real sample {file_name} is not in tests/fixtures/flashscore")
    results = asyncio.run(_fetch_and_parse(), loop_factory=asyncio.SelectorEventLoop)
    return distinct_teams(results)


@pytest.fixture(scope="module")
def real_names(real_teams: tuple[DistinctTeam, ...]) -> tuple[str, ...]:
    return tuple(team.name for team in real_teams)


def _accented(name: str) -> str:
    """A variant made by transformation: an acute accent on every vowel."""
    marked = "".join(char + "\u0301" if char in "aeiouAEIOU" else char for char in name)
    return unicodedata.normalize("NFC", marked)


def _punctuated(name: str) -> str:
    """A variant made by transformation: spaces and dots written as other punctuation."""
    return name.replace(" ", " - ").replace(".", " / ")


def _spaced(name: str) -> str:
    """A variant made by transformation: double, tab and no-break spaces, and outer spaces."""
    return "  \t" + name.replace(" ", " \u00a0\t ") + " \u00a0 "


def _deaccented(name: str) -> str:
    """A variant made by transformation: the accents of the NFD form removed."""
    decomposed = unicodedata.normalize("NFD", name)
    return "".join(char for char in decomposed if not unicodedata.combining(char))


VARIANTS: dict[str, Callable[[str], str]] = {
    "upper": str.upper,
    "lower": str.lower,
    "accented": _accented,
    "deaccented": _deaccented,
    "punctuated": _punctuated,
    "spaced": _spaced,
}


def test_the_real_names_are_the_forty_teams_of_the_two_pages(
    real_teams: tuple[DistinctTeam, ...],
) -> None:
    assert len(real_teams) == 40
    assert {team.league_key for team in real_teams} == {PREMIER_LEAGUE_KEY, LA_LIGA_KEY}


def test_real_no_key_is_empty(real_names: tuple[str, ...]) -> None:
    empty = [name for name in real_names if name_key(name) == ""]
    assert empty == []


def test_real_every_key_is_unique_across_both_leagues(real_names: tuple[str, ...]) -> None:
    # If two different real teams ever give the same key, this test fails: do NOT change the rules
    # to hide it, report the pair (the matcher must not guess between them).
    keys: dict[str, list[str]] = {}
    for name in real_names:
        keys.setdefault(name_key(name), []).append(name)
    clashes = {key: names for key, names in keys.items() if len(names) > 1}
    assert clashes == {}
    assert len(keys) == len(real_names)


def test_real_every_key_has_only_lowercase_letters_digits_and_single_spaces(
    real_names: tuple[str, ...],
) -> None:
    # The exact rule is REAL_KEY_PATTERN: a-z and 0-9 in words split by one space, no space at
    # either end.
    wrong = [name for name in real_names if REAL_KEY_PATTERN.fullmatch(name_key(name)) is None]
    assert wrong == []


def test_real_the_function_leaves_every_real_name_untouched(
    real_teams: tuple[DistinctTeam, ...],
) -> None:
    before = tuple(real_teams)
    names_before = [team.name for team in real_teams]
    for team in real_teams:
        name_key(team.name)
    assert tuple(real_teams) == before
    assert [team.name for team in real_teams] == names_before


def test_real_the_two_dotted_names_give_the_keys_the_study_expects(
    real_names: tuple[str, ...],
) -> None:
    # The study (docs/BUILD_LOG.md): two names hold a dot, `Atl. Madrid` and `Dep. A Coruna`.
    assert "Atl. Madrid" in real_names
    assert "Dep. A Coruna" in real_names
    assert name_key("Atl. Madrid") == "atl madrid"
    assert name_key("Dep. A Coruna") == "dep a coruna"


def test_real_no_real_name_holds_a_letter_that_the_non_decomposing_rule_touches(
    real_names: tuple[str, ...],
) -> None:
    # The evidence for rule 7: the real names are ASCII, so no letter is mapped by us.
    non_ascii = [name for name in real_names if not name.isascii()]
    assert non_ascii == []


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_real_a_variant_of_a_name_gives_the_same_key_as_the_name(
    real_names: tuple[str, ...], variant: str
) -> None:
    transform = VARIANTS[variant]
    different = [name for name in real_names if name_key(transform(name)) != name_key(name)]
    assert different == []


def test_real_the_variants_are_really_different_text(real_names: tuple[str, ...]) -> None:
    # Guards the test above: a variant that returned its input would prove nothing. Upper case,
    # the spaced variant and the accented one (every real name has a vowel) differ from the name
    # for every real name. The punctuated one differs for the names with a space or a dot.
    for name in real_names:
        assert VARIANTS["upper"](name) != name
        assert VARIANTS["spaced"](name) != name
        assert VARIANTS["accented"](name) != name
        if " " in name or "." in name:
            assert VARIANTS["punctuated"](name) != name


def test_real_the_variants_of_one_team_never_give_the_key_of_another_team(
    real_names: tuple[str, ...],
) -> None:
    owner = {name_key(name): name for name in real_names}
    for name in real_names:
        for label, transform in VARIANTS.items():
            variant_key = name_key(transform(name))
            assert owner.get(variant_key) == name, f"{label} variant of {name!r}"


def test_real_the_keys_are_the_same_in_a_second_call(real_names: tuple[str, ...]) -> None:
    first = [name_key(name) for name in real_names]
    second = [name_key(name) for name in real_names]
    assert first == second
    assert [name_key(key) for key in first] == first


def test_the_real_pages_are_unchanged_by_these_tests() -> None:
    hashes = _hash_folder()
    present = [name for name in SAMPLE_SHA256 if name in hashes]
    if not present:
        pytest.skip("no real fixtures page in tests/fixtures/flashscore: nothing to compare")
    for name in present:
        assert hashes[name] == SAMPLE_SHA256[name]
