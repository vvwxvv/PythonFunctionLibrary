#!/usr/bin/env python3
"""
name_refiner.py — Production-grade text-to-slug utility.

Converts arbitrary text into a clean, separator-joined slug suitable
for filenames, dictionary keys, or URL segments.

Design notes
------------
* Unicode-safe by default: letters from any language (Chinese,
  accented Latin, etc.) are preserved rather than stripped. The
  original version's `[a-zA-Z0-9]` character classes would silently
  delete all non-ASCII text — e.g. "上海 K11 展览" would come out as
  just "_k11_" with the Chinese characters gone. Pass `ascii_only=True`
  to opt into the old stripping behavior.
* A letter immediately followed by a digit gets a separator inserted
  between them ("desert1" -> "desert_1"), matching the original
  function's behavior. This also affects things like "K11" -> "k_11",
  which may or may not be what you want for proper nouns / venue
  names — set `split_number_boundary=False` to disable it.
* Never returns an empty string — falls back to a configurable default
  if cleaning leaves nothing usable (e.g. input was only punctuation).
* All regex patterns are precompiled at import time so calling this in
  a tight loop (batch-renaming thousands of files) stays fast.
* `slugify_filename()` preserves the file extension untouched instead
  of mangling "photo.JPG" into "photo_jpg".
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

__all__ = ["slugify", "slugify_filename"]

# ---- precompiled patterns (built once at import time) --------------------- #

_LETTER_DIGIT_BOUNDARY = re.compile(r'([^\W\d_])(\d)', flags=re.UNICODE)
_ASCII_LETTER_DIGIT_BOUNDARY = re.compile(r'([a-zA-Z])(\d)')

_WHITESPACE = re.compile(r'\s+', flags=re.UNICODE)
_NON_WORD = re.compile(r'[^\w\s]', flags=re.UNICODE)
_ASCII_NON_ALNUM = re.compile(r'[^a-zA-Z0-9\s]')

_EXT_STRIP = re.compile(r'[^\w]', flags=re.UNICODE)


def slugify(
    text: str,
    *,
    separator: str = "_",
    lowercase: bool = True,
    ascii_only: bool = False,
    split_number_boundary: bool = True,
    max_length: int | None = None,
    fallback: str = "untitled",
) -> str:
    """
    Convert free text into a clean, separator-joined slug.

    Args:
        text: Input text to clean. Must be a str — pass str(x)
            explicitly if you have something else, so accidental
            wrong-type calls (e.g. passing a Path or None) fail loudly
            instead of silently stringifying into garbage.
        separator: Character(s) used to join tokens (default "_").
        lowercase: Lowercase the result. No visible effect on
            languages without case (e.g. Chinese) but applied for
            consistency across mixed-language text.
        ascii_only: If True, letters outside a-z/A-Z/0-9 (including
            Chinese, accented Latin, etc.) are treated as symbols and
            stripped rather than preserved. Default False, so
            multilingual text such as "上海 K11" survives intact.
            Accented Latin (café) is transliterated toward its closest
            ASCII form rather than just dropped, so "café" -> "cafe"
            rather than "caf".
        split_number_boundary: Insert `separator` between a letter and
            an immediately following digit (e.g. "desert1" ->
            "desert_1"). Set False to keep them joined — useful if
            your text contains proper nouns like "K11" that you don't
            want split into "k_11".
        max_length: If given, truncate the result to this many
            characters (trimming any trailing separator left behind
            by the cut).
        fallback: Returned when cleaning leaves nothing usable (e.g.
            input was only punctuation, or an empty string). This
            function never returns "".

    Returns:
        The cleaned slug.

    Raises:
        TypeError: if `text` is not a str.
    """
    if not isinstance(text, str):
        raise TypeError(f"slugify() expects a str, got {type(text).__name__}")

    if not text:
        return fallback

    cleaned = text

    if ascii_only:
        cleaned = unicodedata.normalize("NFKD", cleaned)
        cleaned = cleaned.encode("ascii", "ignore").decode("ascii")

    if lowercase:
        cleaned = cleaned.lower()

    if split_number_boundary:
        boundary = (_ASCII_LETTER_DIGIT_BOUNDARY if ascii_only
                    else _LETTER_DIGIT_BOUNDARY)
        cleaned = boundary.sub(r'\1' + separator + r'\2', cleaned)

    non_word = _ASCII_NON_ALNUM if ascii_only else _NON_WORD
    cleaned = non_word.sub(separator, cleaned)
    cleaned = _WHITESPACE.sub(separator, cleaned)

    if separator:
        cleaned = re.sub(re.escape(separator) + r'+', separator, cleaned)
        cleaned = cleaned.strip(separator)

    if not cleaned:
        return fallback

    if max_length is not None and len(cleaned) > max_length:
        cleaned = cleaned[:max_length].rstrip(separator) or fallback

    return cleaned


def slugify_filename(
    path_or_name: str,
    *,
    separator: str = "_",
    lowercase: bool = True,
    ascii_only: bool = False,
    split_number_boundary: bool = True,
    max_length: int | None = None,
    fallback: str = "untitled",
) -> str:
    """
    Like `slugify`, but preserves the file extension untouched (aside
    from optional lowercasing and symbol-stripping within the
    extension itself), instead of turning "photo.JPG" into
    "photo_jpg". Any directory components in `path_or_name` are
    dropped — only the filename is cleaned.

    Dotfiles with no real stem (e.g. ".gitignore") are treated as
    having no extension and cleaned as a whole.

    Raises:
        TypeError: if `path_or_name` is not a str.
    """
    if not isinstance(path_or_name, str):
        raise TypeError(
            f"slugify_filename() expects a str, got {type(path_or_name).__name__}")

    name = Path(path_or_name).name
    stem, dot, ext = name.rpartition(".")

    if not dot or not stem:
        stem, ext = name, ""

    slug_stem = slugify(
        stem,
        separator=separator,
        lowercase=lowercase,
        ascii_only=ascii_only,
        split_number_boundary=split_number_boundary,
        max_length=max_length,
        fallback=fallback,
    )

    if ext:
        clean_ext = ext.lower() if lowercase else ext
        clean_ext = _EXT_STRIP.sub("", clean_ext)
        if clean_ext:
            return f"{slug_stem}.{clean_ext}"

    return slug_stem


# =========================================================================== #
# Self-tests — run with: python text_slug.py
# =========================================================================== #

if __name__ == "__main__":
    # --- parity with the original function's documented example --- #
    assert slugify(
        "400 million years ago, it was the ocean, and 400 million "
        "years later, it is the desert1"
    ) == (
        "400_million_years_ago_it_was_the_ocean_and_400_million_"
        "years_later_it_is_the_desert_1"
    )

    # --- original "additional test cases" --- #
    cases = [
        ("Hello, World! How are you?", "hello_world_how_are_you"),
        ("File@Name#123$%^&*()", "file_name_123"),
        ("Multiple    spaces   here", "multiple_spaces_here"),
        ("Special@#$%Characters!!!", "special_characters"),
        ("Numbers123 and Text456", "numbers_123_and_text_456"),
        ("My Vacation Photo (2023).jpg", "my_vacation_photo_2023_jpg"),
        ("Document@#$%Final.pdf", "document_final_pdf"),
        ("A Bite of the Moon1.jpg", "a_bite_of_the_moon_1_jpg"),
        ("SOLO EXHIBITION- Hotel Smoke and Ash2.JPG",
         "solo_exhibition_hotel_smoke_and_ash_2_jpg"),
        ("The Cambrian Period5.JPG", "the_cambrian_period_5_jpg"),
    ]
    for text, expected in cases:
        got = slugify(text)
        assert got == expected, f"{text!r} -> {got!r}, expected {expected!r}"

    # --- Unicode / Chinese text is preserved, not stripped --- #
    assert slugify("上海 展览") == "上海_展览"
    assert "上海" in slugify("Shanghai 上海 K11 exhibition")

    # --- accented Latin handling --- #
    assert slugify("café", ascii_only=True) == "cafe"
    assert slugify("café", ascii_only=False) == "café"

    # --- never returns empty string --- #
    assert slugify("!!!@@@###") == "untitled"
    assert slugify("!!!", fallback="unnamed") == "unnamed"

    # --- type safety --- #
    try:
        slugify(None)  # type: ignore[arg-type]
        assert False, "expected TypeError"
    except TypeError:
        pass

    # --- split_number_boundary can be disabled for proper nouns --- #
    assert slugify("K11", split_number_boundary=False) == "k11"
    assert slugify("K11", split_number_boundary=True) == "k_11"

    # --- max_length truncation --- #
    assert slugify("a_very_long_piece_of_text_indeed", max_length=10) \
        .startswith("a_very")
    assert len(slugify("a_very_long_piece_of_text_indeed", max_length=10)) <= 10

    # --- slugify_filename preserves extension --- #
    assert slugify_filename("My Vacation Photo (2023).JPG") == \
        "my_vacation_photo_2023.jpg"
    assert slugify_filename("Document@#$%Final.PDF") == "document_final.pdf"
    assert slugify_filename("no_extension_here") == "no_extension_here"
    assert slugify_filename(".gitignore") == "gitignore"
    assert slugify_filename("some/dir/A Bite of the Moon1.jpg") == \
        "a_bite_of_the_moon_1.jpg"

    print("All self-tests passed.\n")

    print("Sample outputs:")
    demo_cases = [
        "400 million years ago, it was the ocean, and 400 million "
        "years later, it is the desert1",
        "SOLO EXHIBITION- Hotel Smoke and Ash2.JPG",
        "上海 K11 展览 Shanghai",
        "café Übermensch naïve",
        "My Vacation Photo (2023).jpg",
    ]
    for d in demo_cases:
        print(f"  {d!r}\n    -> slugify:          {slugify(d)!r}")
        print(f"    -> slugify_filename: {slugify_filename(d)!r}")