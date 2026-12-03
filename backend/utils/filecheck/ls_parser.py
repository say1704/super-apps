"""Parser for pasted `ls -l` / `ls -lah` output.

Terminal output reaches this app via copy/paste, so it arrives slightly damaged
more often than not: a leading `-` eaten by a chat client, a link count missing on
BusyBox, irregular spacing. A line that fails to parse used to be dropped in
silence, which made it look like the file was *absent* on that server -- the worst
possible lie for a tool people use to verify backups.

So parsing happens in two stages, and whatever still fails is reported rather than
discarded:

1. The strict GNU/BusyBox pattern (fast path, unchanged behaviour).
2. A tokeniser anchored on the *timestamp*, which is the most distinctive part of
   an `ls` line. The filename follows it, the size precedes it, and the remaining
   leading tokens are assigned positionally.
"""

import re
from dataclasses import dataclass, field

LINE_PATTERN = re.compile(
    r"^([drwxrwxrwxstl\-]{10}[+@.]?)\s+"
    r"(\d+)\s+"
    r"(\S+)\s+"
    r"(\S+)\s+"
    r"(\S+)\s+"
    r"(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}|\w{3}\s+\d{1,2}\s+(?:\d{1,2}:\d{2}|\d{4}))\s+"
    r"(.+)$"
)

# Any timestamp `ls` can emit: ISO (--time-style=long-iso / full-iso) or the
# traditional `Mon D HH:MM` / `Mon D  YYYY` pair.
_TIMESTAMP_ANY = re.compile(
    r"(?<!\S)("
    r"\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:\s*[+-]\d{4})?"
    r"|[A-Za-z]{3}\s+\d{1,2}\s+(?:\d{1,2}:\d{2}(?::\d{2})?|\d{4})"
    r")(?=\s)"
)

# Permission token with an OPTIONAL leading file-type character, so a paste that
# lost its leading `-` (`rw-rw----+`) is still recognised.
_PERM_TOKEN = re.compile(r"^(?P<type>[dlbcpsDnP-]?)(?P<mode>[rwxsStTlL-]{9})(?P<acl>[+@.]?)$")


@dataclass
class ParsedFile:
    filename: str
    permission: str
    links: int
    owner: str
    group: str
    size: str
    timestamp: str
    is_symlink: bool
    symlink_target: str = ""


@dataclass
class ParseOutcome:
    """Everything the parser saw, including what it could not read."""

    files: list[ParsedFile] = field(default_factory=list)
    unparsed_lines: list[str] = field(default_factory=list)
    total_lines: int = 0


def _normalize_permission(token: str) -> str:
    """Pad a 9-character permission back to the canonical 10-character form."""
    m = _PERM_TOKEN.match(token)
    if not m:
        return token
    return f"{m.group('type') or '-'}{m.group('mode')}{m.group('acl')}"


def _split_symlink(raw_filename: str) -> tuple[str, bool, str]:
    if " -> " in raw_filename:
        name, target = raw_filename.split(" -> ", 1)
        return name, True, target
    return raw_filename, False, ""


def _build(permission, links, owner, group, size, timestamp, raw_filename) -> ParsedFile:
    filename, is_symlink, symlink_target = _split_symlink(raw_filename)
    return ParsedFile(
        filename=filename,
        permission=_normalize_permission(permission),
        links=links,
        owner=owner,
        group=group,
        size=size,
        timestamp=timestamp,
        is_symlink=is_symlink,
        symlink_target=symlink_target,
    )


def _parse_loose(line: str) -> ParsedFile | None:
    """Timestamp-anchored fallback for lines the strict pattern rejects."""
    m = _TIMESTAMP_ANY.search(line)
    if not m:
        return None

    head = line[: m.start()].split()
    raw_filename = line[m.end() :].strip()
    if not head or not raw_filename:
        return None

    size = head[-1]
    rest = head[:-1]
    if not rest:
        return None

    permission = rest[0]
    # Reject lines whose first token isn't permission-shaped: inventing a file
    # from an unrelated line is as harmful as dropping a real one.
    if not _PERM_TOKEN.match(permission):
        return None

    middle = rest[1:]
    links = 0
    owner = ""
    group = ""
    if len(middle) >= 3:
        if middle[0].isdigit():
            links = int(middle[0])
        owner, group = middle[-2], middle[-1]
    elif len(middle) == 2:
        owner, group = middle[0], middle[1]
    elif len(middle) == 1:
        owner = middle[0]

    return _build(permission, links, owner, group, size, m.group(1), raw_filename)


def parse_ls_output(text: str) -> ParseOutcome:
    outcome = ParseOutcome()
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("total"):
            continue
        outcome.total_lines += 1

        m = LINE_PATTERN.match(line)
        if m:
            outcome.files.append(
                _build(
                    m.group(1),
                    int(m.group(2)),
                    m.group(3),
                    m.group(4),
                    m.group(5),
                    m.group(6),
                    m.group(7),
                )
            )
            continue

        parsed = _parse_loose(line)
        if parsed is not None:
            outcome.files.append(parsed)
        else:
            outcome.unparsed_lines.append(line)
    return outcome
