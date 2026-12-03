"""Parser for pasted NetBackup catalog listings.

Column layout of the export (confirmed against the user's data):

    1   Backup ID            Server-DEV1767202201
    2   Backup Date          Jan 1, 2026 12:30:01 AM
    3   Type                 bck
    4   Schedule             daily-diferential-incremental
    5   Policy               backup-nbu
    6   Media ID             @aaaac
    7   Copy Number          1
    8.. flags                Yes / No / null ...
    last Expiration          Jan 1, 2028 12:30:01 AM

The first version of this parser split on separators and read columns by
position. Real pastes break that constantly: tabs collapse into single spaces or
non-breaking spaces, empty columns vanish, and one shifted column makes every
later field -- including the copy number -- read the wrong cell. The same Backup
ID then shows up as a mismatch or as missing on both sides.

So a row is now read by anchors instead of positions:

* the Backup ID is the first token, whatever the separator;
* dates are found by pattern -- the first is the backup date, the last the
  expiration;
* the cells between them are split with real tabs when present (exact, empty
  cells preserved) and by whitespace otherwise (best effort), with the copy
  number located as the first small integer rather than assumed at index 7.
"""

import re
from dataclasses import dataclass, field

# Unicode spaces that console / browser copies put where tabs used to be
# (NBSP, figure space, narrow NBSP, ideographic space).
_UNICODE_SPACES = re.compile("[   　]")

_HEADER_FIRST_CELLS = {"backup id", "backupid", "image id", "imageid"}

_DATE = re.compile(
    r"(?<![\w/-])("
    # Jan 1, 2026 12:30:01 AM  /  January 1, 2026
    r"[A-Za-z]{3,9}\.?\s+\d{1,2},\s*\d{4}(?:\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AaPp][Mm])?)?"
    # 1/1/2026 12:30:01 AM
    r"|\d{1,2}/\d{1,2}/\d{4}(?:\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AaPp][Mm])?)?"
    # 2026-01-01 00:30:01
    r"|\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?"
    r")(?![\w/-])"
)

_COPY_NUMBER = re.compile(r"^\d{1,2}$")


@dataclass
class ParsedBackup:
    backup_id: str
    backup_date: str = ""
    type: str = ""
    schedule: str = ""
    policy: str = ""
    media_id: str = ""
    copy_number: str = ""
    expiration: str = ""
    extra_columns: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.backup_id}#{self.copy_number}" if self.copy_number else self.backup_id


@dataclass
class BackupParseOutcome:
    records: list[ParsedBackup] = field(default_factory=list)
    unparsed_lines: list[str] = field(default_factory=list)
    total_lines: int = 0


def _middle_cells(middle: str, tabbed: bool) -> list[str]:
    """Split the text between the backup date and the expiration into cells."""
    if tabbed:
        cells = [c.strip() for c in middle.split("\t")]
        # the separator right after the date produces one leading empty cell
        if cells and not cells[0]:
            cells.pop(0)
    else:
        cells = middle.split()
    while cells and not cells[-1]:
        cells.pop()
    return cells


def _assign_cells(record: ParsedBackup, cells: list[str], tabbed: bool) -> None:
    if tabbed:
        # Tabs preserve empty cells, so positions are trustworthy.
        get = lambda i: cells[i] if i < len(cells) else ""  # noqa: E731
        record.type, record.schedule, record.policy, record.media_id = get(0), get(1), get(2), get(3)
        copy = get(4)
        record.copy_number = copy if _COPY_NUMBER.match(copy) else ""
        record.extra_columns = cells[5:]
        return

    # Whitespace-separated: empty cells are gone, so anchor on the copy number.
    copy_idx = next((i for i, c in enumerate(cells) if _COPY_NUMBER.match(c)), None)
    if copy_idx is None:
        before, after = cells, []
    else:
        before, after = cells[:copy_idx], cells[copy_idx + 1 :]
        record.copy_number = cells[copy_idx]

    before = list(before)
    if len(before) >= 4 or (before and before[-1].startswith("@")):
        record.media_id = before.pop()
    for name in ("type", "schedule", "policy"):
        if before:
            setattr(record, name, before.pop(0))
    if before:  # more words than expected: keep them with the policy
        record.policy = " ".join([record.policy, *before]).strip()
    record.extra_columns = after


def parse_netbackup_line(raw_line: str) -> ParsedBackup | None:
    line = _UNICODE_SPACES.sub(" ", raw_line).strip()
    tokens = line.split()
    if not tokens:
        return None

    record = ParsedBackup(backup_id=tokens[0])
    rest_start = line.index(tokens[0]) + len(tokens[0])
    rest = line[rest_start:]

    dates = list(_DATE.finditer(rest))
    if not dates:
        # A bare list of Backup IDs is a legitimate input; anything else with
        # no date is not a catalog row and must not be invented into one.
        return record if len(tokens) == 1 else None

    record.backup_date = re.sub(r"\s+", " ", dates[0].group(1))
    if len(dates) >= 2:
        record.expiration = re.sub(r"\s+", " ", dates[-1].group(1))
        middle = rest[dates[0].end() : dates[-1].start()]
    else:
        middle = rest[dates[0].end() :]

    tabbed = "\t" in raw_line
    _assign_cells(record, _middle_cells(middle, tabbed), tabbed)
    return record


def parse_netbackup_output(text: str) -> BackupParseOutcome:
    outcome = BackupParseOutcome()
    for raw_line in (text or "").splitlines():
        if not raw_line.strip():
            continue

        first_cell = re.split(r"\t| {2,}", _UNICODE_SPACES.sub(" ", raw_line).strip())[0]
        if first_cell.strip().casefold() in _HEADER_FIRST_CELLS:
            continue  # column header row, not data

        outcome.total_lines += 1
        record = parse_netbackup_line(raw_line)
        if record is None:
            outcome.unparsed_lines.append(raw_line.strip())
        else:
            outcome.records.append(record)
    return outcome
