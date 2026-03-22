"""
Text utility helpers.

General-purpose string manipulation functions used by the chunker, the
normaliser, and the graph builder:

  - `slugify`        : convert an arbitrary string to a URL/URI-safe slug
  - `normalise_name` : strip honorifics and normalise whitespace in entity names
  - `detect_encoding`: sniff character encoding of uploaded bytes before decoding
"""

import re
import unicodedata


def slugify(text: str) -> str:
    """
    Convert *text* to a lowercase, underscore-separated URI-safe slug.

    Normalises Unicode to ASCII, lowercases, replaces non-alphanumeric runs
    with a single underscore, and strips leading/trailing underscores.

    Examples
    --------
    >>> slugify("Mr. Fitzwilliam Darcy")
    'mr_fitzwilliam_darcy'
    >>> slugify("Wuthering Heights (estate)")
    'wuthering_heights_estate'
    >>> slugify("  Chapter I: The Beginning  ")
    'chapter_i_the_beginning'
    """
    # Decompose Unicode, drop combining marks, re-encode to ASCII
    normalised = unicodedata.normalize("NFKD", text)
    ascii_text = normalised.encode("ascii", "ignore").decode("ascii")
    lowered = ascii_text.lower()
    # Replace any run of non-alphanumeric characters with a single underscore
    slug = re.sub(r"[^a-z0-9]+", "_", lowered)
    # Strip leading / trailing underscores
    slug = slug.strip("_")
    return slug


def normalise_name(name: str) -> str:
    """
    Strip common English honorifics and normalise whitespace.

    Examples
    --------
    >>> normalise_name("  Mr.  Darcy ")
    'Darcy'
    >>> normalise_name("Miss Elizabeth Bennet")
    'Elizabeth Bennet'
    >>> normalise_name("Dr. Jekyll")
    'Jekyll'
    """
    _HONORIFICS = re.compile(
        r"\b(Mr\.?|Mrs\.?|Miss|Ms\.?|Dr\.?|Sir|Lady|Lord|Rev\.?)\s*",
        re.IGNORECASE,
    )
    stripped = _HONORIFICS.sub("", name)
    return re.sub(r"\s+", " ", stripped).strip()


def detect_encoding(data: bytes) -> str:
    """
    Sniff the character encoding of *data*.

    Tries charset-normalizer (preferred) then chardet; falls back to "utf-8"
    if neither is available or detection is inconclusive.

    Returns the detected encoding name (e.g. "utf-8", "latin-1").
    """
    try:
        from charset_normalizer import from_bytes  # type: ignore[import]

        result = from_bytes(data).best()
        if result is not None:
            return result.encoding
    except ImportError:
        pass

    try:
        import chardet  # type: ignore[import]

        detected = chardet.detect(data)
        encoding = detected.get("encoding")
        confidence = detected.get("confidence", 0.0) or 0.0
        if encoding and confidence > 0.5:
            return encoding
    except ImportError:
        pass

    return "utf-8"
