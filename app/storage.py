"""Local confidential storage for settings, cases, documents, and exports."""

from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import dotenv_values

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
EXPORTS_DIR = DATA_DIR / "exports"
SETTINGS_FILE = DATA_DIR / "settings.json"
CASES_FILE = DATA_DIR / "cases.json"
DOCUMENTS_FILE = DATA_DIR / "documents.json"
ENV_FILE = BASE_DIR / ".env"


DEFAULT_SETTINGS: dict[str, Any] = {
    "gemini_api_key": "",
    "court_name": "THE PRINCIPAL DISTRICT AND SESSIONS JUDGE, CHENNAI",
    "court_level": "District & Sessions Court",
    "judge_name": "Hon'ble Thiru / Tmt. [Presiding Officer Name]",
    "judge_designation": "Presiding Officer / District & Sessions Judge",
    "stenographer_name": "",
    "default_capture_mode": "SMART",
    "default_language": "en-IN",
    "font_size_mode": "large",
    "custom_abbreviations": [],
}


def normalize_custom_abbreviations(raw: Any) -> list[dict[str, str]]:
    """Normalize user-defined shorthand entries into deduplicated {short, full} dicts."""
    if not isinstance(raw, list):
        return []
    seen: dict[str, int] = {}
    cleaned: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        short = str(item.get("short") or "").strip()
        full = str(item.get("full") or "").strip()
        if not short or not full:
            continue
        key = short.lower()
        entry = {"short": short, "full": full}
        if key in seen:
            cleaned[seen[key]] = entry
        else:
            seen[key] = len(cleaned)
            cleaned.append(entry)
    return cleaned


def normalize_file_index(raw: Any) -> list[dict[str, str]]:
    """Normalize case file index rows into {date, description, pages} dicts."""
    if isinstance(raw, str):
        rows: list[dict[str, str]] = []
        for line in raw.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            parts = [p.strip() for p in stripped.split("|", 2)]
            if len(parts) == 1:
                rows.append({"date": "", "description": parts[0], "pages": ""})
            elif len(parts) == 2:
                rows.append({"date": parts[0], "description": parts[1], "pages": ""})
            else:
                rows.append({"date": parts[0], "description": parts[1], "pages": parts[2]})
        return rows
    if not isinstance(raw, list):
        return []
    cleaned: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        date = str(item.get("date") or "").strip()
        description = str(item.get("description") or "").strip()
        pages = str(item.get("pages") or "").strip()
        if date or description or pages:
            cleaned.append({"date": date, "description": description, "pages": pages})
    return cleaned


def normalize_chambers_notes(raw: Any) -> list[dict[str, str]]:
    """Normalize dated chambers notes into {date, note} dicts."""
    if isinstance(raw, str):
        notes: list[dict[str, str]] = []
        for line in raw.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if "|" in stripped:
                date_part, note_part = [p.strip() for p in stripped.split("|", 1)]
                if date_part or note_part:
                    notes.append({"date": date_part, "note": note_part})
            else:
                notes.append({"date": "", "note": stripped})
        return notes
    if not isinstance(raw, list):
        return []
    cleaned: list[dict[str, str]] = []
    for item in raw:
        if isinstance(item, dict):
            date = str(item.get("date") or "").strip()
            note = str(item.get("note") or "").strip()
            if date or note:
                cleaned.append({"date": date, "note": note})
        elif isinstance(item, str) and item.strip():
            cleaned.append({"date": "", "note": item.strip()})
    return cleaned


def ensure_storage() -> None:
    """Create local data directories and seed initial empty/sample files."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)

    if not SETTINGS_FILE.exists():
        _write_json(SETTINGS_FILE, DEFAULT_SETTINGS)

    if not CASES_FILE.exists():
        sample_cases = [
            {
                "id": "sample-case-001",
                "case_number": "O.S. No. 104 / 2026",
                "court_name": DEFAULT_SETTINGS["court_name"],
                "court_level": "District & Sessions Court",
                "petitioner": "Shri Ramesh Kumar",
                "respondent": "Shri Suresh Nair",
                "judge_name": DEFAULT_SETTINGS["judge_name"],
                "stage": "For Plaintiff Evidence (PW-1 Cross-Examination)",
                "next_hearing_date": datetime.now().strftime("%Y-%m-%d"),
                "hearing_time": "10:30 AM",
                "confidential": False,
                "exhibits": [
                    "Ex. P-1: Registered Sale Deed dated 14.03.2021",
                    "Ex. P-2: Legal Notice dated 08.01.2026 with Postal Receipt",
                ],
                "file_index": [
                    {"date": "10.01.2026", "description": "Plaint with List of Documents", "pages": "1-18"},
                    {"date": "04.02.2026", "description": "Written Statement of Defendant", "pages": "19-28"},
                ],
                "chambers_notes": [
                    {"date": "08.01.2026", "note": "Verify original postal receipt on Ex. P-2 during cross-examination."}
                ],
                "notes": "Sample practice case. You can edit or delete this anytime.",
                "is_sample": True,
                "created_at": _now_iso(),
                "updated_at": _now_iso(),
            }
        ]
        _write_json(CASES_FILE, sample_cases)

    if not DOCUMENTS_FILE.exists():
        _write_json(DOCUMENTS_FILE, [])


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default


def _write_json(path: Path, payload: Any) -> None:
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp_path.replace(path)


def get_settings_raw() -> dict[str, Any]:
    """Return full internal settings including resolved API key."""
    ensure_storage()
    stored = _read_json(SETTINGS_FILE, {})
    merged = {**DEFAULT_SETTINGS, **stored}
    merged["custom_abbreviations"] = normalize_custom_abbreviations(
        merged.get("custom_abbreviations")
    )

    env_vals = dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}
    resolved_key = (
        merged.get("gemini_api_key")
        or env_vals.get("GEMINI_API_KEY")
        or env_vals.get("GOOGLE_API_KEY")
        or os.environ.get("GEMINI_API_KEY")
        or os.environ.get("GOOGLE_API_KEY")
        or ""
    ).strip()
    merged["resolved_api_key"] = resolved_key
    return merged


def mask_api_key(key: str) -> str:
    """Mask an API key safely for UI display."""
    key = (key or "").strip()
    if not key:
        return ""
    if len(key) <= 8:
        return "•" * len(key)
    return f"{key[:4]}••••••••{key[-4:]}"


def get_public_settings() -> dict[str, Any]:
    """Return settings safe to expose to the browser (never returns raw key)."""
    raw = get_settings_raw()
    key = raw.pop("resolved_api_key", "")
    raw.pop("gemini_api_key", None)
    raw["api_key_configured"] = bool(key)
    raw["api_key_masked"] = mask_api_key(key)
    return raw


def update_settings(updates: dict[str, Any]) -> dict[str, Any]:
    """Persist non-empty updates to settings.json and optional .env."""
    ensure_storage()
    current = _read_json(SETTINGS_FILE, dict(DEFAULT_SETTINGS))
    allowed_fields = {
        "court_name",
        "court_level",
        "judge_name",
        "judge_designation",
        "stenographer_name",
        "default_capture_mode",
        "default_language",
        "font_size_mode",
    }
    for field in allowed_fields:
        if field in updates and updates[field] is not None:
            current[field] = str(updates[field]).strip()

    if "custom_abbreviations" in updates and updates["custom_abbreviations"] is not None:
        current["custom_abbreviations"] = normalize_custom_abbreviations(
            updates["custom_abbreviations"]
        )

    if "gemini_api_key" in updates:
        new_key = str(updates["gemini_api_key"] or "").strip()
        # Only overwrite if explicitly clearing or setting a real non-masked value
        if updates.get("clear_api_key"):
            current["gemini_api_key"] = ""
        elif new_key and "••••" not in new_key:
            current["gemini_api_key"] = new_key

    _write_json(SETTINGS_FILE, current)
    return get_public_settings()


def list_cases() -> list[dict[str, Any]]:
    ensure_storage()
    cases = _read_json(CASES_FILE, [])
    return sorted(cases, key=lambda c: c.get("next_hearing_date") or "9999-99-99")


def save_case(payload: dict[str, Any]) -> dict[str, Any]:
    ensure_storage()
    cases = _read_json(CASES_FILE, [])
    case_id = str(payload.get("id") or "").strip() or f"case-{uuid.uuid4().hex[:8]}"
    now = _now_iso()

    exhibits_raw = payload.get("exhibits", [])
    if isinstance(exhibits_raw, str):
        exhibits = [line.strip() for line in exhibits_raw.splitlines() if line.strip()]
    else:
        exhibits = [str(item).strip() for item in exhibits_raw if str(item).strip()]

    existing = next((c for c in cases if c.get("id") == case_id), None)
    file_index = (
        normalize_file_index(payload["file_index"])
        if "file_index" in payload
        else normalize_file_index(existing.get("file_index", []) if existing else [])
    )
    chambers_notes = (
        normalize_chambers_notes(payload["chambers_notes"])
        if "chambers_notes" in payload
        else normalize_chambers_notes(existing.get("chambers_notes", []) if existing else [])
    )
    hearing_time = (
        str(payload.get("hearing_time") or "").strip()
        if "hearing_time" in payload
        else str(existing.get("hearing_time") or "").strip() if existing else ""
    )
    record = {
        "id": case_id,
        "case_number": str(payload.get("case_number") or "").strip(),
        "court_name": str(payload.get("court_name") or "").strip(),
        "court_level": str(payload.get("court_level") or "District & Sessions Court").strip(),
        "petitioner": str(payload.get("petitioner") or "").strip(),
        "respondent": str(payload.get("respondent") or "").strip(),
        "judge_name": str(payload.get("judge_name") or "").strip(),
        "stage": str(payload.get("stage") or "").strip(),
        "next_hearing_date": str(payload.get("next_hearing_date") or "").strip(),
        "hearing_time": hearing_time,
        "confidential": bool(payload.get("confidential", False)),
        "exhibits": exhibits,
        "file_index": file_index,
        "chambers_notes": chambers_notes,
        "notes": str(payload.get("notes") or "").strip(),
        "is_sample": False,
        "created_at": existing.get("created_at", now) if existing else now,
        "updated_at": now,
    }

    cases = [c for c in cases if c.get("id") != case_id]
    cases.append(record)
    _write_json(CASES_FILE, cases)
    return record


def delete_case(case_id: str) -> bool:
    ensure_storage()
    cases = _read_json(CASES_FILE, [])
    new_cases = [c for c in cases if c.get("id") != case_id]
    if len(new_cases) == len(cases):
        return False
    _write_json(CASES_FILE, new_cases)
    return True


def add_case_exhibit(case_id: str, exhibit_text: str) -> dict[str, Any] | None:
    """Append a non-empty, non-duplicate exhibit line to an existing case."""
    ensure_storage()
    cid = str(case_id or "").strip()
    cleaned = str(exhibit_text or "").strip()
    cases = _read_json(CASES_FILE, [])
    target = next((c for c in cases if c.get("id") == cid), None)
    if target is None:
        return None

    exhibits = [str(item).strip() for item in (target.get("exhibits") or []) if str(item).strip()]
    if cleaned and cleaned.lower() not in {item.lower() for item in exhibits}:
        exhibits.append(cleaned)
        target["exhibits"] = exhibits
        target["updated_at"] = _now_iso()
        _write_json(CASES_FILE, cases)
    return target


def add_case_file_index(case_id: str, entry: dict[str, Any]) -> dict[str, Any] | None:
    """Append a non-empty, non-duplicate file index item {date, description, pages} to a case."""
    ensure_storage()
    cid = str(case_id or "").strip()
    cases = _read_json(CASES_FILE, [])
    target = next((c for c in cases if c.get("id") == cid), None)
    if target is None:
        return None

    date = str((entry or {}).get("date") or "").strip()
    description = str((entry or {}).get("description") or "").strip()
    pages = str((entry or {}).get("pages") or "").strip()
    existing_items = normalize_file_index(target.get("file_index") or [])
    if description or date or pages:
        sig = (date.lower(), description.lower(), pages.lower())
        existing_sigs = {
            (i["date"].lower(), i["description"].lower(), i["pages"].lower()) for i in existing_items
        }
        if sig not in existing_sigs:
            existing_items.append({"date": date, "description": description, "pages": pages})
            target["file_index"] = existing_items
            target["updated_at"] = _now_iso()
            _write_json(CASES_FILE, cases)
    return target


def add_case_chambers_note(case_id: str, entry: dict[str, Any]) -> dict[str, Any] | None:
    """Append a non-empty, non-duplicate dated chambers note {date, note} to a case."""
    ensure_storage()
    cid = str(case_id or "").strip()
    cases = _read_json(CASES_FILE, [])
    target = next((c for c in cases if c.get("id") == cid), None)
    if target is None:
        return None

    date = str((entry or {}).get("date") or "").strip()
    note = str((entry or {}).get("note") or "").strip()
    existing_notes = normalize_chambers_notes(target.get("chambers_notes") or [])
    if note:
        sig = (date.lower(), note.lower())
        existing_sigs = {(n["date"].lower(), n["note"].lower()) for n in existing_notes}
        if sig not in existing_sigs:
            existing_notes.append({"date": date, "note": note})
            target["chambers_notes"] = existing_notes
            target["updated_at"] = _now_iso()
            _write_json(CASES_FILE, cases)
    return target


def list_documents() -> list[dict[str, Any]]:
    ensure_storage()
    docs = _read_json(DOCUMENTS_FILE, [])
    return sorted(docs, key=lambda d: d.get("updated_at") or "", reverse=True)


def save_document(payload: dict[str, Any]) -> dict[str, Any]:
    ensure_storage()
    docs = _read_json(DOCUMENTS_FILE, [])
    doc_id = str(payload.get("id") or "").strip() or f"doc-{uuid.uuid4().hex[:8]}"
    now = _now_iso()
    existing = next((d for d in docs if d.get("id") == doc_id), None)

    record = {
        "id": doc_id,
        "case_id": str(payload.get("case_id") or "").strip(),
        "case_number": str(payload.get("case_number") or "").strip(),
        "doc_type": str(payload.get("doc_type") or "Transcript").strip(),
        "title": str(payload.get("title") or "").strip() or "Untitled Court Record",
        "court_name": str(payload.get("court_name") or "").strip(),
        "court_level": str(payload.get("court_level") or "District & Sessions Court").strip(),
        "petitioner": str(payload.get("petitioner") or "").strip(),
        "respondent": str(payload.get("respondent") or "").strip(),
        "judge_name": str(payload.get("judge_name") or "").strip(),
        "hearing_date": str(payload.get("hearing_date") or datetime.now().strftime("%d.%m.%Y")).strip(),
        "status": str(payload.get("status") or "Draft").strip(),
        "confidential": bool(payload.get("confidential", False)),
        "raw_text": str(payload.get("raw_text") or ""),
        "formatted_text": str(payload.get("formatted_text") or ""),
        "created_at": existing.get("created_at", now) if existing else now,
        "updated_at": now,
    }

    docs = [d for d in docs if d.get("id") != doc_id]
    docs.append(record)
    _write_json(DOCUMENTS_FILE, docs)
    return record


def delete_document(doc_id: str) -> bool:
    ensure_storage()
    docs = _read_json(DOCUMENTS_FILE, [])
    new_docs = [d for d in docs if d.get("id") != doc_id]
    if len(new_docs) == len(docs):
        return False
    _write_json(DOCUMENTS_FILE, new_docs)
    return True


def safe_filename(name: str, default: str = "court_document") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (name or "").strip()).strip("._")
    return cleaned[:80] or default
