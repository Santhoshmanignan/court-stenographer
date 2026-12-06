"""Offline deterministic Indian legal shorthand expansion and document formatting."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

# Curated Indian courtroom vocabulary for Gemini speech biasing (<= 100 phrases).
LEGAL_VOCABULARY: list[str] = [
    "Hon'ble",
    "Learned Counsel",
    "Presiding Officer",
    "Coram",
    "Petitioner",
    "Respondent",
    "Plaintiff",
    "Defendant",
    "Appellant",
    "Accused",
    "Complainant",
    "Prosecution",
    "PW-1",
    "PW-2",
    "DW-1",
    "CW-1",
    "Ex. P-1",
    "Ex. D-1",
    "R.O. & A.C.",
    "CrPC",
    "BNSS",
    "IPC",
    "BNS",
    "BSA",
    "CPC",
    "NI Act",
    "Vakalatnama",
    "Interlocutory Application",
    "Examination-in-Chief",
    "Cross-Examination",
    "Re-Examination",
    "Adjourned",
    "Infructuous",
    "Cognizance",
    "Chargesheet",
    "Anticipatory Bail",
    "Regular Bail",
    "Surety",
    "Decree",
    "Plaint",
    "Written Statement",
    "Affidavit",
    "Rejoinder",
    "Counter Affidavit",
    "Stay",
    "Status Quo",
    "Ex Parte",
    "Sine Die",
    "Jurisdiction",
    "Maintainability",
    "Locus Standi",
    "Prima Facie",
    "Res Judicata",
    "Bailable",
    "Non-Bailable",
    "Cognizable",
    "Compoundable",
    "Acquitted",
    "Convicted",
    "Summons",
    "Proclamation",
    "Attachment",
    "Injunction",
    "Caveat",
    "Writ Petition",
    "Mandamus",
    "Certiorari",
    "Habeas Corpus",
    "Special Leave Petition",
    "FIR",
    "Mahazar",
    "Panchnama",
    "Inquest",
    "Post-Mortem",
    "Sheristadar",
    "Bench Clerk",
    "Court Master",
]


_SHORTHAND_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bu/ss(?=\s|$|[.,;:])", re.IGNORECASE), "under Sections"),
    (re.compile(r"\bu/s(?=\s|$|[.,;:])", re.IGNORECASE), "under Section"),
    (re.compile(r"\br/w(?=\s|$|[.,;:])", re.IGNORECASE), "read with"),
    (re.compile(r"\bu/o(?=\s|$|[.,;:])", re.IGNORECASE), "under Order"),
    (re.compile(r"\bu/r(?=\s|$|[.,;:])", re.IGNORECASE), "under Rule"),
    (re.compile(r"\bu/a(?=\s|$|[.,;:])", re.IGNORECASE), "under Article"),
    (re.compile(r"\bLd\.(?=\s|$)", re.IGNORECASE), "Learned"),
    (re.compile(r"\badj\.(?=\s|$|[,;:])", re.IGNORECASE), "adjourned"),
    (re.compile(r"\bpetr\.(?=\s|$|[,;:])", re.IGNORECASE), "Petitioner"),
    (re.compile(r"\bresp\.(?=\s|$|[,;:])", re.IGNORECASE), "Respondent"),
    (re.compile(r"\bplff\.(?=\s|$|[,;:])", re.IGNORECASE), "Plaintiff"),
    (re.compile(r"\bdeft\.(?=\s|$|[,;:])", re.IGNORECASE), "Defendant"),
    (re.compile(r"\bappln\.(?=\s|$|[,;:])", re.IGNORECASE), "Application"),
    (re.compile(r"\bN\.D\.O\.H\.?(?=\s|$|[,;:])", re.IGNORECASE), "Next Date of Hearing"),
    (re.compile(r"\bV/c(?=\s|$|[.,;:])", re.IGNORECASE), "Video Conferencing"),
    (re.compile(r"\bhonble\b", re.IGNORECASE), "Hon'ble"),
    (re.compile(r"\bhon'ble\b", re.IGNORECASE), "Hon'ble"),
]


def _apply_custom_abbreviations(
    text: str,
    custom_abbreviations: list[dict[str, str]] | None,
) -> str:
    """Apply user-defined shorthand entries case-insensitively on token/punctuation boundaries."""
    if not custom_abbreviations:
        return text

    mapping: dict[str, str] = {}
    ordered_shorts: list[str] = []
    for item in custom_abbreviations:
        if not isinstance(item, dict):
            continue
        short = str(item.get("short") or "").strip()
        full = str(item.get("full") or "").strip()
        if not short or not full:
            continue
        key = short.lower()
        if key not in mapping:
            ordered_shorts.append(short)
        mapping[key] = full

    if not ordered_shorts:
        return text

    patterns: list[str] = []
    for short in sorted(ordered_shorts, key=len, reverse=True):
        right = (
            r"(?=\s|$|[,;:?!)\]'\"])"
            if short.endswith(".")
            else r"(?=\s|$|[.,;:?!)\]'\"])"
        )
        patterns.append(rf"(?<![\w/.'-]){re.escape(short)}{right}")

    combined = re.compile("|".join(patterns), re.IGNORECASE)
    return combined.sub(lambda match: mapping[match.group(0).lower()], text)


def expand_shorthand(
    text: str,
    custom_abbreviations: list[dict[str, str]] | None = None,
) -> str:
    """Expand common Indian legal shorthand and optional custom abbreviations safely."""
    result = text or ""
    # Preserve sentence-ending periods when dotted shorthand sits before a capitalized new sentence or end of text.
    result = re.sub(
        r"(?i:\b(?:deft|petr|resp|plff|appln|adj))\.(?=\s+[A-Z]|$)",
        r"\g<0> .",
        result,
    )
    result = _apply_custom_abbreviations(result, custom_abbreviations)
    for pattern, replacement in _SHORTHAND_REPLACEMENTS:
        result = pattern.sub(replacement, result)
    result = re.sub(r"\s+\.", ".", result)
    # Clean double spaces inside lines while preserving paragraph breaks
    lines = [re.sub(r"[ \t]{2,}", " ", line).strip() for line in result.splitlines()]
    return "\n".join(lines).strip()


_REVIEW_MARKER_RE = re.compile(
    r"\[(?:_{2,}(?::[^\]]*)?|VERIFY:[^\]]*|unclear(?::[^\]]*)?|inaudible|crosstalk|sic|confirm(?::[^\]]*)?|OVERLAPPING SPEECH)\]",
    re.IGNORECASE,
)

_SPEAKER_LABEL_LINE_RE = re.compile(
    r"^(?P<ts>\[\d{2}:\d{2}(?::\d{2})?\]\s+)?"
    r"(?P<label>judge|the\s+court|presiding\s+officer|counsel\s+for\s+petitioner|counsel\s+for\s+respondent|learned\s+counsel(?:\s+for\s+[a-z ]+)?|witness(?:\s*\([^)]+\))?|public\s+prosecutor|court\s+master|pw-\d+|dw-\d+|cw-\d+|q|a)"
    r"\s*:\s*(?P<body>.*)$",
    re.IGNORECASE,
)

_OPERATIVE_SENTENCE_RE = re.compile(
    r"\b(?:adjourned|post(?:\s+the|\s+on|\s+for)?|list(?:\s+on|\s+for)?|accordingly|in\s+the\s+result|allowed|dismissed|disposed|issue\s+notice|issue\s+summons|granted|rejected|directed|stand\s+over)\b",
    re.IGNORECASE,
)


def extract_review_markers(text: str) -> list[str]:
    """Extract deduplicated [____...], [VERIFY:...], [sic], [confirm], [inaudible], [unclear:...], [crosstalk] markers."""
    seen: set[str] = set()
    items: list[str] = []
    for match in _REVIEW_MARKER_RE.finditer(text or ""):
        token = match.group(0).strip()
        key = token.lower()
        if key not in seen:
            seen.add(key)
            items.append(token)
    return items


def normalize_doc_type(doc_type: str) -> str:
    """Map legacy or canonical document type names into ORDER, INTERIM ORDER, JUDGMENT, NOTICE, or LETTER."""
    kind = (doc_type or "ORDER").strip().lower()
    if "interim" in kind:
        return "INTERIM ORDER"
    if "judgment" in kind or "judgement" in kind:
        return "JUDGMENT"
    if "notice" in kind or "summons" in kind:
        return "NOTICE"
    if "letter" in kind or "correspondence" in kind or "memo" in kind:
        return "LETTER"
    return "ORDER"


def _standardize_speaker_labels(text: str) -> tuple[str, bool]:
    """Standardize courtroom speaker prefixes to uppercase (JUDGE:, WITNESS:, Q:, A:, etc.)."""
    changed = False
    out_lines: list[str] = []
    for line in (text or "").splitlines():
        m = _SPEAKER_LABEL_LINE_RE.match(line.strip())
        if m:
            ts = m.group("ts") or ""
            orig_label = m.group("label")
            canon_label = re.sub(r"\s+", " ", orig_label).upper()
            body = m.group("body").strip()
            new_line = f"{ts}{canon_label}: {body}" if body else f"{ts}{canon_label}:"
            if new_line != line.strip():
                changed = True
            out_lines.append(new_line)
        else:
            out_lines.append(line)
    return "\n".join(out_lines), changed


def _split_operative_paragraph(paragraphs: list[str]) -> list[str]:
    """If a single dictated paragraph ends with an operative sentence, separate it into its own paragraph."""
    if len(paragraphs) != 1:
        return paragraphs
    para = paragraphs[0]
    # Split only at sentence boundaries where the preceding word is not a standard legal abbreviation.
    parts = re.split(
        r"(?<!\bNo)(?<!\bEx)(?<!\bRs)(?<!\bMr)(?<!\bDr)(?<!\bSt)(?<!\bP\.W)(?<!\bD\.W)(?<!\bI\.A)(?<!\bO\.S)(?<!\bC\.C)(?<!\bW\.P)(?<!\b[A-Z])\.\s+(?=[A-Z])",
        para,
    )
    if len(parts) < 2:
        return paragraphs
    last_sentence = parts[-1].strip()
    if not _OPERATIVE_SENTENCE_RE.search(last_sentence):
        return paragraphs
    leading = ". ".join(p.strip() for p in parts[:-1]).strip()
    if leading and not leading.endswith((".", "?", "!")):
        leading += "."
    return [p for p in (leading, last_sentence) if p]


def _header_lines(meta: dict[str, Any]) -> list[str]:
    court = (meta.get("court_name") or "[____: COURT NAME]").strip()
    upper_court = court.upper()
    if (
        not upper_court.startswith("IN THE COURT OF")
        and not upper_court.startswith("IN THE HIGH COURT")
        and not upper_court.startswith("IN THE SUPREME COURT")
    ):
        court = f"IN THE COURT OF {court}"
    case_no = (meta.get("case_number") or "[____: CASE NO.]").strip()
    pet = (meta.get("petitioner") or "[____: PETITIONER / PLAINTIFF]").strip()
    resp = (meta.get("respondent") or "[____: RESPONDENT / DEFENDANT]").strip()

    lines = [
        court.upper(),
        case_no,
        "",
        f"{pet} ... Petitioner / Plaintiff",
        "versus",
        f"{resp} ... Respondent / Defendant",
    ]
    if meta.get("confidential"):
        lines.insert(0, "[CONFIDENTIAL / IN-CAMERA PROCEEDING]")
    return lines


def analyze_transcript_offline(
    raw_text: str,
    formatted_text: str,
    transcript_style: str = "proceedings",
    custom_abbreviations: list[dict[str, str]] | None = None,
) -> tuple[list[str], list[str]]:
    """Compute honest deterministic changes_made and needs_decision lists for offline formatting/proofreading."""
    changes: list[str] = []
    expanded_only = expand_shorthand(raw_text, custom_abbreviations=custom_abbreviations)
    if expanded_only != (raw_text or "").strip():
        changes.append("Expanded Indian legal and personal shorthand abbreviations")
    _, label_changed = _standardize_speaker_labels(expanded_only)
    if label_changed:
        changes.append("Standardized courtroom speaker labels (e.g. JUDGE:, COUNSEL:, Q:, A:)")
    if re.search(r"[ \t]{2,}", raw_text or ""):
        changes.append("Normalized spacing and line breaks")
    style = (transcript_style or "proceedings").strip().lower()
    if style != "proofread":
        changes.append("Applied official Indian court heading and closing record structure")
    if not changes and formatted_text:
        changes.append("Verified text formatting and punctuation; no edits required")
    needs_decision = extract_review_markers(formatted_text)
    return changes, needs_decision


def format_transcript_offline(
    raw_text: str,
    transcript_style: str = "proceedings",
    meta: dict[str, Any] | None = None,
    custom_abbreviations: list[dict[str, str]] | None = None,
) -> str:
    """Format raw dictation into a clean Indian court transcript or proofread text without network calls."""
    meta = meta or {}
    expanded = expand_shorthand(raw_text, custom_abbreviations=custom_abbreviations)
    if not expanded:
        return ""

    standardized, _ = _standardize_speaker_labels(expanded)
    style = (transcript_style or "proceedings").strip().lower()

    if style == "proofread":
        return standardized.strip()

    header = _header_lines(meta)
    date_str = (meta.get("hearing_date") or datetime.now().strftime("%d.%m.%Y")).strip()

    if style == "deposition":
        title = "DEPOSITION OF WITNESS"
        body_lines = [
            f"Dated: {date_str}",
            "",
            "Witness Name: [____: Name], Aged about [____: Age] years, S/o / D/o / W/o [____: Parent/Spouse], Occupation: [____: Occupation], Residing at [____: Address].",
            "Solemnly affirmed / Sworn on oath in open Court.",
            "",
            "EXAMINATION-IN-CHIEF / RECORDED STATEMENT:",
            standardized,
            "",
            "(Read over to the witness and admitted to be correct — R.O. & A.C.)",
            "",
            "Signature of Witness                    Presiding Officer / Hon'ble Judge",
            "",
            "-- End of record --",
        ]
    else:
        title = "RECORD OF COURT PROCEEDINGS"
        body_lines = [
            f"Dated: {date_str}",
            "",
            standardized,
            "",
            "-- End of record --",
        ]

    return "\n".join([*header, "", title, *body_lines]).strip()


def build_template_offline(
    doc_type: str,
    dictated_text: str,
    meta: dict[str, Any] | None = None,
    custom_abbreviations: list[dict[str, str]] | None = None,
) -> str:
    """Build a structured Indian court ORDER, INTERIM ORDER, JUDGMENT, NOTICE, or LETTER offline."""
    meta = meta or {}
    expanded = expand_shorthand(dictated_text, custom_abbreviations=custom_abbreviations)
    header = _header_lines(meta)
    date_str = (meta.get("hearing_date") or datetime.now().strftime("%d.%m.%Y")).strip()
    canonical_type = normalize_doc_type(doc_type)
    judge_name = (meta.get("judge_name") or "[____: Hon'ble Judge Name]").strip()
    judge_designation = (
        meta.get("judge_designation") or "[____: Judge Designation]"
    ).strip()
    closing_line = (
        str(meta.get("closing_line") or "").strip()
        or "Dictated to the Stenographer, transcribed by him/her, corrected and pronounced by me in open Court on this the ___ day of ______ 20__."
    )

    raw_paragraphs = [p.strip() for p in re.split(r"\n\s*\n", expanded) if p.strip()]
    paragraphs = _split_operative_paragraph(raw_paragraphs)

    if canonical_type == "NOTICE":
        body_paras = paragraphs or [
            "WHEREAS the above-numbered matter is pending before this Hon'ble Court, [____: Dictated appearance date, time, and purpose]."
        ]
        if not any(p.lower().startswith("to,") for p in body_paras):
            body_paras = ["To, [____: Recipient Name & Address]", *body_paras]
        body_paras.append(
            "Take notice that in default of your appearance in person or through duly instructed Counsel on the fixed date and time, the matter shall be heard and decided in your absence in accordance with law."
        )
        numbered = [f"{idx}. {p}" for idx, p in enumerate(body_paras, start=1)]
        closing = (
            str(meta.get("closing_line") or "").strip()
            or f"Given under my hand and the Seal of this Court on {date_str}."
        )
    elif canonical_type == "LETTER":
        body_paras = paragraphs or ["[____: Dictated official communication]"]
        if not any(p.lower().startswith(("to:", "to,")) for p in body_paras):
            case_ref = (meta.get("case_number") or "[____: CASE NO.]").strip()
            body_paras = [
                f"To: [____: Recipient Officer / Registry / Department] (Ref: {case_ref})",
                *body_paras,
            ]
        numbered = [f"{idx}. {p}" for idx, p in enumerate(body_paras, start=1)]
        closing = str(meta.get("closing_line") or "").strip() or closing_line
    elif canonical_type == "JUDGMENT":
        numbered = [f"{idx}. {p}" for idx, p in enumerate(paragraphs, start=1)] or [
            "1. [____: Dictated facts, issues, and findings]",
            "2. [____: Operative direction / decree]",
        ]
        closing = closing_line
    else:
        # ORDER or INTERIM ORDER
        numbered = [f"{idx}. {p}" for idx, p in enumerate(paragraphs, start=1)] or [
            "1. Matter called. [____: Appearances].",
            "2. [____: Operative direction and next hearing date].",
        ]
        closing = closing_line

    signature_block = [
        "",
        "Sd/-",
        judge_name,
        judge_designation,
        "",
        closing,
    ]
    return "\n".join(
        [*header, "", canonical_type, f"Dated: {date_str}", "", *numbered, *signature_block]
    ).strip()
