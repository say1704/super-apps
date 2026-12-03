from typing import Literal

from pydantic import BaseModel, Field


class CompareConfig(BaseModel):
    # Which parser to use. "auto" lets the backend sniff the pasted text.
    mode: Literal["auto", "ls", "netbackup"] = "auto"

    # --- filesystem (ls) fields ---
    # compare_filename / compare_relative_path are retained so configs saved by
    # older sessions still deserialize. Neither does anything: the filename IS the
    # match key, and relative_path is never populated.
    compare_filename: bool = False
    compare_relative_path: bool = False
    compare_size: bool = False
    compare_timestamp: bool = False
    compare_permission: bool = False
    compare_owner: bool = False
    compare_group: bool = False

    # --- NetBackup catalog fields ---
    # Backup ID is the match key, so it is always compared.
    compare_backup_date: bool = False
    compare_type: bool = False
    compare_schedule: bool = False
    compare_policy: bool = False
    compare_media_id: bool = False
    compare_copy_number: bool = False
    compare_expiration: bool = False
    compare_extra_columns: bool = False


class CompareRequest(BaseModel):
    source_a_name: str = Field("", max_length=100)
    source_a_path: str = Field("", max_length=500)
    source_a_raw: str = Field(..., min_length=1, max_length=500_000)
    source_b_name: str = Field("", max_length=100)
    source_b_path: str = Field("", max_length=500)
    source_b_raw: str = Field(..., min_length=1, max_length=500_000)
    config: CompareConfig


class FileMetadata(BaseModel):
    """One row from either source.

    Carries both the `ls` and the NetBackup shape; the unused half stays empty.
    A single model keeps the stored JSON, the export code and the result table
    working across both modes without a schema migration.
    """

    filename: str
    relative_path: str
    size: str
    timestamp: str
    permission: str
    owner: str
    group: str

    # NetBackup catalog
    backup_id: str = ""
    backup_date: str = ""
    type: str = ""
    schedule: str = ""
    policy: str = ""
    media_id: str = ""
    copy_number: str = ""
    expiration: str = ""
    extra_columns: list[str] = []


class DiffDetail(BaseModel):
    field: str
    source_a: str
    source_b: str


class CheckResultOut(BaseModel):
    id: int
    session_id: int
    filename: str
    relative_path: str
    status: str
    severity: str
    source_a_data: FileMetadata | None = None
    source_b_data: FileMetadata | None = None
    diff_detail: list[DiffDetail] = []

    model_config = {"from_attributes": True}


class CompareResponse(BaseModel):
    session_id: int
    duration_ms: int
    total_files: int
    match_count: int
    mismatch_count: int
    missing_in_a_count: int
    missing_in_b_count: int
    results: list[CheckResultOut]
    detected_format: str = "ls"
    unparsed_a: list[str] = []
    unparsed_b: list[str] = []
    format_warning: str | None = None
