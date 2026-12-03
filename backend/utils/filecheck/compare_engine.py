import re
import time
from datetime import datetime
from typing import Callable

from .schemas import (
    CheckResultOut,
    CompareConfig,
    CompareResponse,
    DiffDetail,
    FileMetadata,
)
from .format_detector import detect_format
from .ls_parser import ParsedFile, parse_ls_output
from .netbackup_parser import ParsedBackup, parse_netbackup_output
from .size_utils import sizes_equal

_MONTHS = {
    m.lower(): i
    for i, m in enumerate(
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], start=1
    )
}

_TS_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})\s+(\d{2}:\d{2})")
_TS_TRADITIONAL = re.compile(r"^([A-Za-z]{3})\s+(\d{1,2})\s+(?:(\d{1,2}:\d{2})|(\d{4}))")

_FORMAT_LABELS = {"ls": "Filesystem (ls)", "netbackup": "NetBackup Catalog"}


def _parse_ls_timestamp(ts: str) -> tuple[int | None, int, int, str | None] | None:
    """Break an `ls` timestamp into (year, month, day, hh:mm).

    Year and time are optional because `ls` prints one or the other depending on
    how old the file is.
    """
    text = (ts or "").strip()

    m = _TS_ISO.match(text)
    if m:
        return int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)

    m = _TS_TRADITIONAL.match(text)
    if m:
        month = _MONTHS.get(m.group(1).lower())
        if month is None:
            return None
        year = int(m.group(4)) if m.group(4) else None
        return year, month, int(m.group(2)), m.group(3)

    return None


def _timestamps_equal(a: str, b: str) -> bool:
    """Compare `ls` timestamps across the ISO and traditional spellings.

    Only components present on BOTH sides take part: `ls` omits the year for
    recent files and omits the time for old ones, so demanding a component the
    other side never printed would report differences that aren't there. When both
    sides do carry a year it is enforced -- dropping it (as this used to) made
    2025-09-11 compare equal to 2026-09-11.
    """
    pa = _parse_ls_timestamp(a)
    pb = _parse_ls_timestamp(b)
    if pa is None or pb is None:
        return (a or "").strip() == (b or "").strip()

    year_a, month_a, day_a, time_a = pa
    year_b, month_b, day_b, time_b = pb

    if (month_a, day_a) != (month_b, day_b):
        return False
    if year_a is not None and year_b is not None and year_a != year_b:
        return False
    if time_a is not None and time_b is not None and time_a != time_b:
        return False
    return True


def _parse_nbu_datetime(text: str) -> datetime | None:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return None
    for fmt in (
        "%b %d, %Y %I:%M:%S %p",
        "%b %d, %Y %I:%M %p",
        "%b %d, %Y",
        "%B %d, %Y %I:%M:%S %p",
        "%B %d, %Y",
        "%m/%d/%Y %I:%M:%S %p",
        "%m/%d/%Y %I:%M %p",
        "%m/%d/%Y %H:%M:%S",
        "%m/%d/%Y",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
    ):
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    return None


def _nbu_dates_equal(a: str, b: str) -> bool:
    """`Jan 1, 2026 12:30:01 AM`, `Jan 01, 2026 ...` and `1/1/2026 ...` are one instant."""
    da, db = _parse_nbu_datetime(a), _parse_nbu_datetime(b)
    if da is None or db is None:
        return re.sub(r"\s+", " ", (a or "").strip()) == re.sub(r"\s+", " ", (b or "").strip())
    return da == db


def _get_severity(status: str) -> str:
    if status == "MATCH":
        return "info"
    if status in ("MISSING_IN_A", "MISSING_IN_B"):
        return "error"
    return "warning"


# --------------------------------------------------------------------------
# Reconciliation (shared by both modes)
# --------------------------------------------------------------------------


def _reconcile(
    map_a: dict,
    map_b: dict,
    identity: Callable[[object], tuple[str, str]],
    to_metadata: Callable[[object], FileMetadata],
    compute_diffs: Callable[[object, object], list[DiffDetail]],
    session_id: int,
) -> tuple[list[CheckResultOut], dict[str, int]]:
    results: list[CheckResultOut] = []
    counts = {"match": 0, "mismatch": 0, "missing_in_a": 0, "missing_in_b": 0}

    for key, ra in map_a.items():
        filename, relative_path = identity(ra)
        if key not in map_b:
            counts["missing_in_b"] += 1
            results.append(
                CheckResultOut(
                    id=0,
                    session_id=session_id,
                    filename=filename,
                    relative_path=relative_path,
                    status="MISSING_IN_B",
                    severity="error",
                    source_a_data=to_metadata(ra),
                    source_b_data=None,
                    diff_detail=[],
                )
            )
            continue

        rb = map_b[key]
        diffs = compute_diffs(ra, rb)
        status = "MISMATCH" if diffs else "MATCH"
        counts["mismatch" if diffs else "match"] += 1

        results.append(
            CheckResultOut(
                id=0,
                session_id=session_id,
                filename=filename,
                relative_path=relative_path,
                status=status,
                severity=_get_severity(status),
                source_a_data=to_metadata(ra),
                source_b_data=to_metadata(rb),
                diff_detail=diffs,
            )
        )

    for key, rb in map_b.items():
        if key in map_a:
            continue
        filename, relative_path = identity(rb)
        counts["missing_in_a"] += 1
        results.append(
            CheckResultOut(
                id=0,
                session_id=session_id,
                filename=filename,
                relative_path=relative_path,
                status="MISSING_IN_A",
                severity="error",
                source_a_data=None,
                source_b_data=to_metadata(rb),
                diff_detail=[],
            )
        )

    return results, counts


# --------------------------------------------------------------------------
# Filesystem (ls) mode
# --------------------------------------------------------------------------


def _ls_metadata(f: ParsedFile) -> FileMetadata:
    return FileMetadata(
        filename=f.filename,
        relative_path="",
        size=f.size,
        timestamp=f.timestamp,
        permission=f.permission,
        owner=f.owner,
        group=f.group,
    )


def _ls_diffs(config: CompareConfig) -> Callable[[ParsedFile, ParsedFile], list[DiffDetail]]:
    def compute(fa: ParsedFile, fb: ParsedFile) -> list[DiffDetail]:
        diffs: list[DiffDetail] = []
        if config.compare_size and not sizes_equal(fa.size, fb.size):
            diffs.append(DiffDetail(field="size", source_a=fa.size, source_b=fb.size))
        if config.compare_timestamp and not _timestamps_equal(fa.timestamp, fb.timestamp):
            diffs.append(DiffDetail(field="timestamp", source_a=fa.timestamp, source_b=fb.timestamp))
        if config.compare_permission and fa.permission != fb.permission:
            diffs.append(DiffDetail(field="permission", source_a=fa.permission, source_b=fb.permission))
        if config.compare_owner and fa.owner != fb.owner:
            diffs.append(DiffDetail(field="owner", source_a=fa.owner, source_b=fb.owner))
        if config.compare_group and fa.group != fb.group:
            diffs.append(DiffDetail(field="group", source_a=fa.group, source_b=fb.group))
        return diffs

    return compute


# --------------------------------------------------------------------------
# NetBackup catalog mode
# --------------------------------------------------------------------------


def _nbu_metadata(r: ParsedBackup) -> FileMetadata:
    return FileMetadata(
        filename=r.backup_id,
        relative_path=r.copy_number,
        size="",
        timestamp=r.backup_date,
        permission="",
        owner="",
        group="",
        backup_id=r.backup_id,
        backup_date=r.backup_date,
        type=r.type,
        schedule=r.schedule,
        policy=r.policy,
        media_id=r.media_id,
        copy_number=r.copy_number,
        expiration=r.expiration,
        extra_columns=list(r.extra_columns),
    )


def _nbu_diffs(config: CompareConfig) -> Callable[[ParsedBackup, ParsedBackup], list[DiffDetail]]:
    plain_fields = [
        ("type", config.compare_type),
        ("schedule", config.compare_schedule),
        ("policy", config.compare_policy),
        ("media_id", config.compare_media_id),
        ("copy_number", config.compare_copy_number),
    ]

    def compute(ra: ParsedBackup, rb: ParsedBackup) -> list[DiffDetail]:
        diffs: list[DiffDetail] = []
        # A bare list of Backup IDs carries no other columns. Presence is all that
        # can be checked; reporting every field as different would be noise.
        if not ra.backup_date or not rb.backup_date:
            return diffs
        if config.compare_backup_date and not _nbu_dates_equal(ra.backup_date, rb.backup_date):
            diffs.append(
                DiffDetail(field="backup_date", source_a=ra.backup_date, source_b=rb.backup_date)
            )
        if config.compare_expiration and not _nbu_dates_equal(ra.expiration, rb.expiration):
            diffs.append(
                DiffDetail(field="expiration", source_a=ra.expiration, source_b=rb.expiration)
            )
        for name, enabled in plain_fields:
            if not enabled:
                continue
            va, vb = getattr(ra, name), getattr(rb, name)
            if va != vb:
                diffs.append(DiffDetail(field=name, source_a=va, source_b=vb))
        if config.compare_extra_columns and ra.extra_columns != rb.extra_columns:
            diffs.append(
                DiffDetail(
                    field="extra_columns",
                    source_a=" | ".join(ra.extra_columns),
                    source_b=" | ".join(rb.extra_columns),
                )
            )
        return diffs

    return compute


def _pair_backups(
    records_a: list[ParsedBackup], records_b: list[ParsedBackup]
) -> tuple[dict[str, ParsedBackup], dict[str, ParsedBackup]]:
    """Give paired catalog rows identical keys so `_reconcile` lines them up.

    The Backup ID is the identity. Within one Backup ID, rows with the same copy
    number are paired first; whatever is left is paired in order, because a
    replicated or DR catalog routinely lists the same image under a different
    copy number, and a bare list of IDs carries no copy number at all. Those are
    the same backup -- a copy-number difference is reported only when the user
    asks for it (compare_copy_number). Rows left without a partner are missing.
    Nothing is ever overwritten, so duplicates on one side stay visible.
    """
    groups_a: dict[str, list[ParsedBackup]] = {}
    groups_b: dict[str, list[ParsedBackup]] = {}
    for r in records_a:
        groups_a.setdefault(r.backup_id, []).append(r)
    for r in records_b:
        groups_b.setdefault(r.backup_id, []).append(r)

    map_a: dict[str, ParsedBackup] = {}
    map_b: dict[str, ParsedBackup] = {}
    for backup_id in [*groups_a, *(k for k in groups_b if k not in groups_a)]:
        side_a = groups_a.get(backup_id, [])
        side_b = list(groups_b.get(backup_id, []))

        pairs: list[tuple[ParsedBackup, ParsedBackup]] = []
        leftover_a: list[ParsedBackup] = []
        for ra in side_a:
            match = next((rb for rb in side_b if rb.copy_number == ra.copy_number), None)
            if match is None:
                leftover_a.append(ra)
            else:
                side_b.remove(match)
                pairs.append((ra, match))
        pairs.extend(zip(leftover_a, side_b))

        for n, (ra, rb) in enumerate(pairs):
            map_a[f"{backup_id}#{n}"] = ra
            map_b[f"{backup_id}#{n}"] = rb
        for n, ra in enumerate(leftover_a[len(side_b) :]):
            map_a[f"{backup_id}#a{n}"] = ra
        for n, rb in enumerate(side_b[len(leftover_a) :]):
            map_b[f"{backup_id}#b{n}"] = rb

    return map_a, map_b


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------


def resolve_format(source_a_raw: str, source_b_raw: str, config: CompareConfig) -> tuple[str, str | None]:
    """Decide which parser to run, and warn when the two sources disagree."""
    if config.mode != "auto":
        return config.mode, None

    fmt_a = detect_format(source_a_raw)
    fmt_b = detect_format(source_b_raw)
    if fmt_a == fmt_b:
        return fmt_a, None

    warning = (
        f"Source A terdeteksi sebagai {_FORMAT_LABELS[fmt_a]}, "
        f"Source B sebagai {_FORMAT_LABELS[fmt_b]}. "
        f"Keduanya diproses sebagai {_FORMAT_LABELS[fmt_a]} — "
        "pilih mode secara manual jika hasilnya tidak sesuai."
    )
    return fmt_a, warning


def run_comparison(
    source_a_raw: str,
    source_b_raw: str,
    config: CompareConfig,
    session_id: int,
) -> CompareResponse:
    start = time.perf_counter()

    fmt, format_warning = resolve_format(source_a_raw, source_b_raw, config)

    if fmt == "netbackup":
        outcome_a = parse_netbackup_output(source_a_raw)
        outcome_b = parse_netbackup_output(source_b_raw)
        map_a, map_b = _pair_backups(outcome_a.records, outcome_b.records)
        results, counts = _reconcile(
            map_a,
            map_b,
            identity=lambda r: (r.backup_id, r.copy_number),
            to_metadata=_nbu_metadata,
            compute_diffs=_nbu_diffs(config),
            session_id=session_id,
        )
    else:
        outcome_a = parse_ls_output(source_a_raw)
        outcome_b = parse_ls_output(source_b_raw)
        map_a = {f.filename: f for f in outcome_a.files}
        map_b = {f.filename: f for f in outcome_b.files}
        results, counts = _reconcile(
            map_a,
            map_b,
            identity=lambda f: (f.filename, ""),
            to_metadata=_ls_metadata,
            compute_diffs=_ls_diffs(config),
            session_id=session_id,
        )

    total = len(map_a) + len(set(map_b) - set(map_a))
    duration_ms = int((time.perf_counter() - start) * 1000)

    return CompareResponse(
        session_id=session_id,
        duration_ms=duration_ms,
        total_files=total,
        match_count=counts["match"],
        mismatch_count=counts["mismatch"],
        missing_in_a_count=counts["missing_in_a"],
        missing_in_b_count=counts["missing_in_b"],
        results=results,
        detected_format=fmt,
        unparsed_a=outcome_a.unparsed_lines,
        unparsed_b=outcome_b.unparsed_lines,
        format_warning=format_warning,
    )
