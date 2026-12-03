"""Size parsing and comparison helpers.

`ls -lah` renders sizes human-readably while `ls -l` renders exact bytes. To let a
user paste one of each without every row turning into a false MISMATCH, sizes are
normalised to bytes and — when either side lost precision to `-h` — compared at the
coarser of the two precisions.

`to_human_ls` reproduces GNU coreutils' rounding exactly: it rounds *up*, and
promotes to the next unit when the rounded value reaches 1024. Verified against
GNU coreutils 9.4; see tests/test_size_utils.py for the reference values.
"""

import re

_UNITS = ("K", "M", "G", "T", "P", "E", "Z", "Y")

# 194M / 194MB / 194MiB / 194.0M -- all treated as 1024-based, matching `ls -h`.
# (`ls --si` emits the same letters with 1000-based values; the two are
# indistinguishable from the text alone, so we assume the far more common `-h`.)
_HUMAN_SIZE = re.compile(
    r"^(\d+(?:\.\d+)?)\s*([KMGTPEZY])(?:i)?B?$",
    re.IGNORECASE,
)


def parse_size(raw: str) -> tuple[int | None, bool]:
    """Return (bytes, is_exact). bytes is None when the text isn't a size at all."""
    if raw is None:
        return None, False
    text = raw.strip()
    if not text:
        return None, False
    if text.isdigit():
        return int(text), True
    m = _HUMAN_SIZE.match(text)
    if not m:
        return None, False
    number = float(m.group(1))
    power = _UNITS.index(m.group(2).upper()) + 1
    return round(number * (1024**power)), False


def to_human_ls(n: int) -> str:
    """Format n the way `ls -h` would."""
    if n < 1024:
        return str(n)

    idx = 0
    divisor = 1024
    while idx < len(_UNITS) - 1 and n >= divisor * 1024:
        divisor *= 1024
        idx += 1

    while True:
        # Ceiling division, kept in integers so large sizes don't drift in float.
        tenths = -(-n * 10 // divisor)
        if tenths < 100:  # scaled value below 10 -> one decimal place
            return f"{tenths // 10}.{tenths % 10}{_UNITS[idx]}"
        whole = -(-n // divisor)
        if whole >= 1024 and idx < len(_UNITS) - 1:
            divisor *= 1024
            idx += 1
            continue
        return f"{whole}{_UNITS[idx]}"


def canonical_human(raw: str) -> str | None:
    """Re-spell an already-human size the way `ls -h` would spell it.

    Folds `194MB` / `194MiB` / `194.0M` onto the single form `194M`. The number is
    NOT re-rounded: `ls` already rounded it, and rounding a rounded value up a
    second time turns `1.1M` into `1.2M`.
    """
    m = _HUMAN_SIZE.match((raw or "").strip())
    if not m:
        return None
    number = float(m.group(1))
    unit = m.group(2).upper()
    if number < 10:
        return f"{number:.1f}{unit}"
    return f"{round(number)}{unit}"


def sizes_equal(a: str, b: str) -> bool:
    """Compare two ls-style sizes, tolerating a mix of `ls -l` and `ls -lah`."""
    bytes_a, exact_a = parse_size(a)
    bytes_b, exact_b = parse_size(b)

    if bytes_a is None or bytes_b is None:
        return (a or "").strip().casefold() == (b or "").strip().casefold()
    if exact_a and exact_b:
        return bytes_a == bytes_b

    # At least one side was rounded by `-h`, so exact byte counts can't be
    # recovered. Render the exact side the way `ls -h` would have shown it and
    # compare the two human spellings.
    text_a = to_human_ls(bytes_a) if exact_a else canonical_human(a)
    text_b = to_human_ls(bytes_b) if exact_b else canonical_human(b)
    return text_a == text_b
