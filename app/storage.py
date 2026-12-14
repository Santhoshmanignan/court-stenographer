"""Local confidential storage for settings, cases, documents, and exports."""

from __future__ import annotations

import json
import os
import re
import unicodedata
import uuid
from tempfile import NamedTemporaryFile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from contextvars import ContextVar
from dotenv import dotenv_values

from . import protection

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
EXPORTS_DIR = DATA_DIR / "exports"
SETTINGS_FILE = DATA_DIR / "settings.json"
CASES_FILE = DATA_DIR / "cases.json"
DOCUMENTS_FILE = DATA_DIR / "documents.json"
ENV_FILE = BASE_DIR / ".env"


web_root = ContextVar("web_root", default=None)


def current_path(path):
    root = web_root.get()
    return path if root is None else root / path.relative_to(DATA_DIR)


DEFAULT_SETTINGS: dict[str, Any] = {
    "gemini_api_key": "",
    "court_name": "",
    "court_level": "District & Sessions Court",
    "judge_name": "",
    "judge_designation": "",
    "stenographer_name": "",
    "default_capture_mode": "SMART",
    "default_language": "en-IN",
    "local_only": False,
    "templates": {},
    "text_model": "gemini-3.5-flash-lite",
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
    """Create local directories and empty registers on first use."""
    current_path(DATA_DIR).mkdir(parents=True, exist_ok=True)
    current_path(EXPORTS_DIR).mkdir(parents=True, exist_ok=True)

    if not current_path(SETTINGS_FILE).exists():
        _write_json(current_path(SETTINGS_FILE), DEFAULT_SETTINGS)

    if not current_path(CASES_FILE).exists() and not case_backups():
        _write_json(current_path(CASES_FILE), [])

    if not current_path(DOCUMENTS_FILE).exists() and not document_backups():
        _write_json(current_path(DOCUMENTS_FILE), [])


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class RegisterError(RuntimeError):
    def __init__(self, message: str):
        super().__init__(message + " Case writes are paused. Open Case Files to recover a local backup.")


def case_backups() -> list[Path]:
    return sorted((current_path(DATA_DIR) / "backups").glob("cases-*.json"), reverse=True)


def _case_rows(path: Path) -> list[dict[str, Any]]:
    try:
        rows = json.loads(protection.read(path))
        if not isinstance(rows, list) or any(
            not isinstance(row, dict) or not isinstance(row.get("id"), str) for row in rows
        ):
            raise ValueError("Invalid case register")
        return rows
    except (ValueError, OSError) as exc:
        raise RegisterError("The case register could not be read.") from exc


def _read_json(path: Path, default: Any) -> Any:
    if path == current_path(CASES_FILE):
        return _case_rows(path)
    if path == current_path(DOCUMENTS_FILE):
        return document_rows(path)
    if not path.exists():
        return default
    return json.loads(protection.read(path))


def _atomic_write(path: Path, content: bytes) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp_path = Path(tmp.name)
    try:
        temp_path.write_bytes(content)
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)


def _backup_cases(content: bytes) -> None:
    directory = current_path(DATA_DIR) / "backups"
    directory.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    _atomic_write(directory / f"cases-{stamp}-{uuid.uuid4().hex[:8]}.json", content)


def _write_json(path: Path, payload: Any) -> None:
    content = protection.seal(json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8"))
    if path == current_path(DOCUMENTS_FILE) and path.exists():
        document_rows(path)
        directory = current_path(DATA_DIR) / "backups"
        directory.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        if not document_backups():
            _atomic_write(directory / f"documents-{stamp}-0.json", path.read_bytes())
        _atomic_write(directory / f"documents-{stamp}-1.json", content)
    if path == current_path(CASES_FILE) and path.exists():
        _case_rows(path)
        if not case_backups():
            _backup_cases(path.read_bytes())
        _backup_cases(content)
    _atomic_write(path, content)


def restore_cases(backup_name: str) -> None:
    backup = next((p for p in case_backups() if p.name == backup_name), None)
    if backup is None:
        raise ValueError("Choose a filename from --list-backups.")
    _case_rows(backup)
    if current_path(CASES_FILE).exists():
        damaged = current_path(DATA_DIR) / f"cases-before-restore-{uuid.uuid4().hex}.json"
        _atomic_write(damaged, protection.seal(current_path(CASES_FILE).read_bytes()))
    _atomic_write(current_path(CASES_FILE), protection.seal(protection.read(backup)))


def get_settings_raw() -> dict[str, Any]:
    """Return full internal settings including resolved API key."""
    ensure_storage()
    stored = _read_json(current_path(SETTINGS_FILE), {})
    merged = {**DEFAULT_SETTINGS, **stored}
    # Older settings saved the Hydrogen default even without a user choice.
    if stored.get("text_model") == "gemini-4-hydrogen" and not stored.get("model_selected"):
        merged["text_model"] = DEFAULT_SETTINGS["text_model"]
    merged["custom_abbreviations"] = normalize_custom_abbreviations(
        merged.get("custom_abbreviations")
    )

    env_vals = {} if web_root.get() else dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}
    resolved_key = (
        merged.get("gemini_api_key")
        or env_vals.get("GEMINI_API_KEY")
        or env_vals.get("GOOGLE_API_KEY")
        or os.environ.get("GEMINI_API_KEY")
        or os.environ.get("GOOGLE_API_KEY")
        or ""
    ).strip()
    merged["resolved_api_key"] = protection.load_key() if merged.get("credential_saved") else resolved_key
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
    personal = raw.pop("gemini_api_key", None)
    raw["windows_credentials"] = os.name == "nt"
    raw["api_key_configured"] = bool(key)
    raw["api_key_masked"] = mask_api_key(key)
    if web_root.get():
        raw["api_key_masked"] = ""
        raw["key_source"] = "personal" if personal else ("shared" if key else "none")
    return raw


def update_settings(updates: dict[str, Any]) -> dict[str, Any]:
    """Persist non-empty updates to settings.json and optional .env."""
    ensure_storage()
    current = _read_json(current_path(SETTINGS_FILE), dict(DEFAULT_SETTINGS))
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

    if isinstance(updates.get("local_only"), bool):
        current["local_only"] = updates["local_only"]

    if "custom_abbreviations" in updates and updates["custom_abbreviations"] is not None:
        current["custom_abbreviations"] = normalize_custom_abbreviations(
            updates["custom_abbreviations"]
        )

    if updates.get("text_model") in ("gemini-4-hydrogen", "gemini-3.5-flash-lite", "gemini-4-neon"):
        current["text_model"] = updates["text_model"]
        current["model_selected"] = True
    if isinstance(updates.get("templates"), dict):
        current["templates"] = updates["templates"]
    if updates.get("protect_key") and current.get("gemini_api_key") and os.name == "nt":
        protection.save_key(current["gemini_api_key"])
        current["credential_saved"] = True
        current["gemini_api_key"] = ""
    if "gemini_api_key" in updates:
        new_key = str(updates["gemini_api_key"] or "").strip()
        # Only overwrite if explicitly clearing or setting a real non-masked value
        if updates.get("clear_api_key"):
            if current.pop("credential_saved", False):
                protection.delete_key()
            current["gemini_api_key"] = ""
        elif new_key and "••••" not in new_key:
            if current.get("credential_saved"):
                protection.save_key(new_key)
            else:
                current["gemini_api_key"] = new_key

    _write_json(current_path(SETTINGS_FILE), current)
    return get_public_settings()


def list_cases() -> list[dict[str, Any]]:
    ensure_storage()
    cases = _read_json(current_path(CASES_FILE), [])
    return sorted(cases, key=lambda c: c.get("next_hearing_date") or "9999-99-99")


def save_case(payload: dict[str, Any]) -> dict[str, Any]:
    ensure_storage()
    cases = _read_json(current_path(CASES_FILE), [])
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
    _write_json(current_path(CASES_FILE), cases)
    return record


def delete_case(case_id: str) -> bool:
    ensure_storage()
    cases = _read_json(current_path(CASES_FILE), [])
    new_cases = [c for c in cases if c.get("id") != case_id]
    if len(new_cases) == len(cases):
        return False
    _write_json(current_path(CASES_FILE), new_cases)
    return True


def add_case_exhibit(case_id: str, exhibit_text: str) -> dict[str, Any] | None:
    """Append a non-empty, non-duplicate exhibit line to an existing case."""
    ensure_storage()
    cid = str(case_id or "").strip()
    cleaned = str(exhibit_text or "").strip()
    cases = _read_json(current_path(CASES_FILE), [])
    target = next((c for c in cases if c.get("id") == cid), None)
    if target is None:
        return None

    exhibits = [str(item).strip() for item in (target.get("exhibits") or []) if str(item).strip()]
    if cleaned and cleaned.lower() not in {item.lower() for item in exhibits}:
        exhibits.append(cleaned)
        target["exhibits"] = exhibits
        target["updated_at"] = _now_iso()
        _write_json(current_path(CASES_FILE), cases)
    return target


def add_case_file_index(case_id: str, entry: dict[str, Any]) -> dict[str, Any] | None:
    """Append a non-empty, non-duplicate file index item {date, description, pages} to a case."""
    ensure_storage()
    cid = str(case_id or "").strip()
    cases = _read_json(current_path(CASES_FILE), [])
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
            _write_json(current_path(CASES_FILE), cases)
    return target


def add_case_chambers_note(case_id: str, entry: dict[str, Any]) -> dict[str, Any] | None:
    """Append a non-empty, non-duplicate dated chambers note {date, note} to a case."""
    ensure_storage()
    cid = str(case_id or "").strip()
    cases = _read_json(current_path(CASES_FILE), [])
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
            _write_json(current_path(CASES_FILE), cases)
    return target


class DocumentError(RuntimeError):
    pass


def document_backups():
    return sorted((current_path(DATA_DIR) / "backups").glob("documents-*.json"), reverse=True)


def document_rows(path):
    try:
        rows = json.loads(protection.read(path))
        if not isinstance(rows, list) or any(not isinstance(row, dict) or not row.get("id") for row in rows):
            raise ValueError()
        return rows
    except (ValueError, OSError) as exc:
        raise DocumentError("Document register unavailable. Choose a backup in Case Files.") from exc


def restore_documents(name):
    source = next((path for path in document_backups() if path.name == name), None)
    if not source:
        raise ValueError("Select a document backup.")
    document_rows(source)
    if current_path(DOCUMENTS_FILE).exists():
        _atomic_write(current_path(DATA_DIR) / f"before-restore-{uuid.uuid4().hex}.json",
                      protection.seal(current_path(DOCUMENTS_FILE).read_bytes()))
    _atomic_write(current_path(DOCUMENTS_FILE), protection.seal(protection.read(source)))


def list_documents() -> list[dict[str, Any]]:
    ensure_storage()
    docs = _read_json(current_path(DOCUMENTS_FILE), [])
    return sorted(docs, key=lambda d: d.get("updated_at") or "", reverse=True)


def save_document(payload: dict[str, Any]) -> dict[str, Any]:
    ensure_storage()
    docs = _read_json(current_path(DOCUMENTS_FILE), [])
    doc_id = str(payload.get("id") or "").strip() or f"doc-{uuid.uuid4().hex[:8]}"
    now = _now_iso()
    existing = next((d for d in docs if d.get("id") == doc_id), None)
    if existing is None and payload.get("revision") is not None:
        raise ValueError("This document was deleted. Save a copy to continue.")
    if existing:
        if existing.get("case_id", "") != (payload.get("case_id") or ""):
            raise ValueError("This document belongs to another case. Start a new dictation.")
        if payload.get("revision") is not None and payload["revision"] != existing.get("revision", 1):
            raise ValueError("A newer revision exists. Reopen the document or save a copy.")

    record = {
        "id": doc_id,
        "revision": existing.get("revision", 1) + 1 if existing else 1,
        "engine": payload.get("engine", ""),
        "source": payload.get("source", ""),
        "review_notes": payload.get("review_notes", []),
        "case_id": str(payload.get("case_id") or "").strip(),
        "case_number": str(payload.get("case_number") or "").strip(),
        "doc_type": str(payload.get("doc_type") or "Transcript").strip(),
        "title": str(payload.get("title") or "").strip() or "Untitled Court Record",
        "court_name": str(payload.get("court_name") or "").strip(),
        "court_level": str(payload.get("court_level") or "District & Sessions Court").strip(),
        "petitioner": str(payload.get("petitioner") or "").strip(),
        "respondent": str(payload.get("respondent") or "").strip(),
        "judge_name": str(payload.get("judge_name") or "").strip(),
        "hearing_date": str(payload.get("hearing_date") or "").strip(),
        "status": str(payload.get("status") or "Draft").strip(),
        "confidential": bool(payload.get("confidential", False)),
        "raw_text": str(payload.get("raw_text") or ""),
        "formatted_text": str(payload.get("formatted_text") or ""),
        "created_at": existing.get("created_at", now) if existing else now,
        "updated_at": now,
    }

    docs = [d for d in docs if d.get("id") != doc_id]
    docs.append(record)
    _write_json(current_path(DOCUMENTS_FILE), docs)
    return record


def delete_document(doc_id: str) -> bool:
    ensure_storage()
    docs = _read_json(current_path(DOCUMENTS_FILE), [])
    new_docs = [d for d in docs if d.get("id") != doc_id]
    if len(new_docs) == len(docs):
        return False
    _write_json(current_path(DOCUMENTS_FILE), new_docs)
    return True


def safe_filename(name: str, default: str = "court_document") -> str:
    normalized = unicodedata.normalize("NFC", name or "")
    chars = (c if c.isalnum() or unicodedata.category(c).startswith("M") or c in "._-"
             else "_" for c in normalized)
    cleaned = re.sub("_+", "_", "".join(chars)).strip("._")[:80].rstrip(".")
    if cleaned.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL",
                                           *(f"COM{i}" for i in range(1, 10)),
                                           *(f"LPT{i}" for i in range(1, 10))}:
        cleaned = "_" + cleaned
    return cleaned or default


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Recover a local case register with the app closed.")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--list-backups", action="store_true")
    action.add_argument("--restore", metavar="BACKUP_FILENAME")
    args = parser.parse_args()
    if protection.enabled() and not args.list_backups:
        parser.error("Unlock the app and restore encrypted cases from Case Files.")
    if args.list_backups:
        backups = case_backups()
        print("\n".join(p.name for p in backups) or "No case backups available.")
        if backups:
            print("Close the app and run python -m app.storage --restore BACKUP_FILENAME")
    else:
        restore_cases(args.restore)
        print("Case register restored. Any previous register was preserved in data.")
