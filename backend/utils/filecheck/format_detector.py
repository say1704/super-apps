"""Guess whether pasted text is `ls` output or a NetBackup catalog listing.

Kept deliberately simple and biased towards "ls": that is the format the app
already handled, so an uncertain guess should not change existing behaviour.
"""

import re
from typing import Literal

Format = Literal["ls", "netbackup"]

# `Jan 1, 2026 12:30:01 AM` -- the comma plus AM/PM never appears in `ls` output.
_NBU_DATE = re.compile(
    r"[A-Za-z]{3,9}\s+\d{1,2},\s*\d{4}"
    r"|\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}:\d{2}",
)
# A bare Backup ID on its own line: `<client>` followed by a 10-digit ctime.
_BARE_BACKUP_ID = re.compile(r"^\S*\d{10}$")
_UNICODE_SPACES = re.compile(r"[   　]")
_LS_LINE_START = re.compile(r"^[dlbcpsDnP-]?[rwxsStTlL-]{9}[+@.]?\s")


def detect_format(text: str) -> Format:
    ls_score = 0
    nbu_score = 0

    for raw_line in (text or "").splitlines():
        line = _UNICODE_SPACES.sub(" ", raw_line).strip()
        if not line or line.startswith("total"):
            continue
        # No separator requirement: pastes often collapse the tabs to single
        # spaces, and the date shape alone never occurs in `ls` output.
        if _NBU_DATE.search(line) or _BARE_BACKUP_ID.match(line):
            nbu_score += 1
        elif _LS_LINE_START.match(line):
            ls_score += 1

    return "netbackup" if nbu_score > ls_score else "ls"
