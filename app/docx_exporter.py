"""Official Indian court Word (.docx) document exporter."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
import re
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt

from . import storage
from .storage import EXPORTS_DIR, safe_filename

_CENTERED_MARKERS = (
    "IN THE COURT OF",
    "IN THE HIGH COURT",
    "IN THE SUPREME COURT",
    "VERSUS",
    "ORDER",
    "INTERIM ORDER",
    "JUDGMENT",
    "NOTICE",
    "LETTER",
    "COURT NOTICE / SUMMONS",
    "DEPOSITION OF WITNESS",
    "RECORD OF COURT PROCEEDINGS",
    "RECORD OF COURT PROCEEDINGS / TRANSCRIPT",
    "OFFICIAL CHAMBERS CORRESPONDENCE / OFFICE MEMO",
    "[CONFIDENTIAL / IN-CAMERA PROCEEDING]",
    "-- END OF RECORD --",
    "--- TRANSLATION (",
)

_UNDERLINED_HEADINGS = {
    "ORDER",
    "INTERIM ORDER",
    "JUDGMENT",
    "NOTICE",
    "LETTER",
    "COURT NOTICE / SUMMONS",
    "DEPOSITION OF WITNESS",
    "RECORD OF COURT PROCEEDINGS",
}

_QA_DIRECT_RE = re.compile(r"^(?P<qa>[QA](?:\d+)?[.:])(?:\s+(?P<body>.*)|$)")
_QA_SPEAKER_RE = re.compile(
    r"^(?P<speaker>[A-Z0-9][A-Z0-9 .()\-/]{1,64}:)\s*(?P<qa>[QA](?:\d+)?[.:])(?:\s+(?P<body>.*)|$)"
)
_PROC_SPEAKER_RE = re.compile(
    r"^(?P<prefix>(?:\[\d{2}:\d{2}(?::\d{2})?\]\s+)?(?:THE\s+COURT|JUDGE|PRESIDING\s+OFFICER|COUNSEL(?:\s+FOR\s+[A-Z ]+)?|LEARNED\s+COUNSEL(?:\s+FOR\s+[A-Z ]+)?|WITNESS(?:\s*\([^)]+\))?|PUBLIC\s+PROSECUTOR|APP|COURT\s+MASTER|PW-\d+|DW-\d+|CW-\d+|ACCUSED|COMPLAINANT):)(?:\s+(?P<body>.*)|$)",
    re.IGNORECASE,
)
_PLACEHOLDER_TOKEN_RE = re.compile(
    r"(\[_{2,}(?::[^\]]*)?\]|\[(?:VERIFY:[^\]]*|unclear(?::[^\]]*)?|inaudible|crosstalk|sic|confirm(?::[^\]]*)?|OVERLAPPING SPEECH)\])",
    re.IGNORECASE,
)
_ROAC_RE = re.compile(r"\bR\.?\s*O\.?\s*&\s*A\.?\s*C\.?", re.IGNORECASE)
_CLOSING_NOTE_PREFIXES = (
    "DICTATED TO THE STENOGRAPHER",
    "(DICTATED TO THE STENOGRAPHER",
    "(TRANSCRIBED FROM COURT",
    "GIVEN UNDER MY HAND",
    "BY ORDER OF THE COURT",
    "YOURS FAITHFULLY",
)
_SIGNATURE_PREFIXES = (
    "SD/-",
    "SIGNATURE OF",
    "PRESIDING OFFICER",
    "HON'BLE JUDGE",
    "[HON'BLE JUDGE",
    "BY ORDER OF",
    "YOURS FAITHFULLY",
    "(BY ORDER",
    "[COURT OFFICER",
    "SHERISTADAR",
    "REGISTRAR",
    "STENOGRAPHER",
)


def _add_run(
    paragraph: Any,
    text: str,
    *,
    size: Pt = Pt(12),
    bold: bool = False,
    italic: bool = False,
    underline: bool = False,
) -> Any:
    run = paragraph.add_run(text)
    run.font.name = "Times New Roman"
    run.font.size = size
    run.bold = bold
    run.italic = italic
    run.underline = underline
    return run


def _add_body_runs(paragraph: Any, text: str, *, size: Pt = Pt(12), base_bold: bool = False) -> None:
    """Emit body text while bolding inline [____...], [unclear:...], [inaudible], [sic], [confirm] markers."""
    if not text:
        return
    parts = _PLACEHOLDER_TOKEN_RE.split(text)
    for idx, part in enumerate(parts):
        if not part:
            continue
        is_marker = idx % 2 == 1
        _add_run(paragraph, part, size=size, bold=base_bold or is_marker)


def _add_page_number_footer(section: Any, case_number: str = "") -> None:
    """Add a crisp right-aligned footer with optional case number and Word PAGE field."""
    footer = section.footer
    footer_para = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    footer_para.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    footer_para.paragraph_format.space_before = Pt(0)
    footer_para.paragraph_format.space_after = Pt(0)

    clean_case = (case_number or "").strip()
    prefix = f"{clean_case}  |  Page " if clean_case else "Page "
    _add_run(footer_para, prefix, size=Pt(9))

    fld_simple = OxmlElement("w:fldSimple")
    fld_simple.set(qn("w:instr"), "PAGE")

    fld_run = OxmlElement("w:r")
    fld_rpr = OxmlElement("w:rPr")
    r_fonts = OxmlElement("w:rFonts")
    r_fonts.set(qn("w:ascii"), "Times New Roman")
    r_fonts.set(qn("w:hAnsi"), "Times New Roman")
    fld_rpr.append(r_fonts)
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), "18")
    sz_cs = OxmlElement("w:szCs")
    sz_cs.set(qn("w:val"), "18")
    fld_rpr.append(sz)
    fld_rpr.append(sz_cs)
    fld_run.append(fld_rpr)

    fld_text = OxmlElement("w:t")
    fld_text.text = "1"
    fld_run.append(fld_text)
    fld_simple.append(fld_run)
    footer_para._p.append(fld_simple)


def create_court_docx_bytes(
    content_text: str,
    title: str = "Court Document",
    case_number: str = "",
    confidential: bool = False,
) -> tuple[bytes, Path]:
    """Render court text into a properly styled Indian court .docx file and save a local copy."""
    doc = Document()

    printable_width = Inches(6.0)
    # Standard Indian court paper margins (Left 1.5" binding margin, 1" elsewhere)
    for section in doc.sections:
        section.page_width = Inches(210 / 25.4)
        section.page_height = Inches(297 / 25.4)
        section.top_margin = Inches(1.0)
        section.bottom_margin = Inches(1.0)
        section.left_margin = Inches(1.5)
        section.right_margin = Inches(1.0)
        printable_width = section.page_width - section.left_margin - section.right_margin

        if confidential:
            hdr = section.header.paragraphs[0]
            hdr.alignment = WD_ALIGN_PARAGRAPH.CENTER
            _add_run(
                hdr,
                "CONFIDENTIAL — FOR OFFICIAL JUDICIAL USE ONLY",
                size=Pt(9),
                bold=True,
            )

        _add_page_number_footer(section, case_number=case_number)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Times New Roman"
    normal_style.font.size = Pt(12)
    normal_style.paragraph_format.line_spacing = 1.5
    normal_style.paragraph_format.space_after = Pt(6)

    lines = (content_text or "").splitlines()
    after_closing_note = False
    in_signature_block = False
    prev_was_blank = False

    for raw_line in lines:
        line = raw_line.rstrip()
        if not line:
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(4)
            prev_was_blank = True
            in_signature_block = False
            continue

        stripped = line.strip()
        upper = stripped.upper()
        p = doc.add_paragraph()
        p.paragraph_format.line_spacing = 1.5
        p.paragraph_format.space_after = Pt(6)

        is_centered = any(upper == m or upper.startswith(m) for m in _CENTERED_MARKERS) or (
            case_number and stripped == case_number.strip()
        )
        is_heading = (
            upper
            in {
                "ORDER",
                "INTERIM ORDER",
                "JUDGMENT",
                "NOTICE",
                "LETTER",
                "COURT NOTICE / SUMMONS",
                "DEPOSITION OF WITNESS",
                "RECORD OF COURT PROCEEDINGS",
                "RECORD OF COURT PROCEEDINGS / TRANSCRIPT",
                "OFFICIAL CHAMBERS CORRESPONDENCE / OFFICE MEMO",
                "VERSUS",
            }
            or upper.startswith("IN THE COURT OF")
            or upper.startswith("IN THE HIGH COURT")
            or upper.startswith("IN THE SUPREME COURT")
            or upper.startswith("--- TRANSLATION (")
        )

        # Two-column signature line (e.g. "Signature of Witness        Presiding Officer / Hon'ble Judge")
        two_col_sig = re.split(r"\s{4,}", stripped)
        is_two_col_signature = len(two_col_sig) == 2 and any(
            any(tok in part.upper() for tok in ("SIGNATURE", "STENOGRAPHER", "PRESIDING OFFICER", "JUDGE"))
            for part in two_col_sig
        )

        qa_speaker_match = _QA_SPEAKER_RE.match(stripped)
        qa_direct_match = None if qa_speaker_match else _QA_DIRECT_RE.match(stripped)
        if qa_direct_match and qa_direct_match.group("qa").upper().startswith("A."):
            body_preview = (qa_direct_match.group("body") or "").strip()
            if re.match(r"^[A-Z]\.", body_preview):
                qa_direct_match = None
        proc_speaker_match = (
            None if (qa_speaker_match or qa_direct_match) else _PROC_SPEAKER_RE.match(stripped)
        )

        is_roac = bool(_ROAC_RE.search(stripped))
        is_closing_note = any(upper.startswith(prefix) for prefix in _CLOSING_NOTE_PREFIXES)
        matches_sig_prefix = (
            any(upper.startswith(prefix) for prefix in _SIGNATURE_PREFIXES)
            and len(stripped) <= 70
            and not stripped.endswith(".")
        )
        is_single_signature = (
            not is_centered
            and not is_roac
            and not is_closing_note
            and not qa_speaker_match
            and not qa_direct_match
            and not proc_speaker_match
            and (
                upper == "SD/-"
                or matches_sig_prefix
                or (in_signature_block and len(stripped) <= 90)
                or (after_closing_note and len(stripped) <= 90)
            )
        )

        if is_centered:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            if upper == "-- END OF RECORD --":
                p.paragraph_format.space_before = Pt(12)
                p.paragraph_format.space_after = Pt(6)
                _add_run(p, stripped, size=Pt(11), italic=True)
            else:
                if upper.startswith("--- TRANSLATION ("):
                    p.paragraph_format.space_before = Pt(14)
                _add_run(
                    p,
                    stripped,
                    size=Pt(13 if is_heading else 12),
                    bold=is_heading,
                    underline=upper in _UNDERLINED_HEADINGS,
                )
            after_closing_note = False
            in_signature_block = False
        elif is_two_col_signature:
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.space_before = Pt(18 if prev_was_blank else 24)
            p.paragraph_format.space_after = Pt(6)
            p.paragraph_format.tab_stops.add_tab_stop(printable_width, WD_TAB_ALIGNMENT.RIGHT)
            _add_run(p, f"{two_col_sig[0].strip()}\t{two_col_sig[1].strip()}", size=Pt(12), bold=True)
            after_closing_note = False
            in_signature_block = False
        elif is_roac:
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.space_before = Pt(12)
            p.paragraph_format.space_after = Pt(16)
            _add_run(p, stripped, size=Pt(12), italic=True)
            after_closing_note = True
            in_signature_block = False
        elif is_closing_note and not is_single_signature:
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.space_before = Pt(12)
            p.paragraph_format.space_after = Pt(16)
            _add_run(p, stripped, size=Pt(12), italic=upper.startswith("(") or upper.startswith("DICTATED TO"))
            after_closing_note = True
            in_signature_block = False
        elif is_single_signature:
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            if upper == "SD/-":
                p.paragraph_format.space_before = Pt(16 if prev_was_blank else 20)
                p.paragraph_format.space_after = Pt(2)
                _add_run(p, stripped, size=Pt(12), bold=True)
                in_signature_block = True
            elif in_signature_block:
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(2)
                _add_body_runs(p, stripped, size=Pt(12), base_bold=True)
            elif upper.startswith(("BY ORDER OF", "YOURS FAITHFULLY")):
                p.paragraph_format.space_before = Pt(16 if prev_was_blank else 20)
                p.paragraph_format.space_after = Pt(6)
                _add_run(p, stripped, size=Pt(12))
                after_closing_note = True
            else:
                p.paragraph_format.space_before = Pt(14 if prev_was_blank and after_closing_note else 6)
                p.paragraph_format.space_after = Pt(6)
                _add_body_runs(p, stripped, size=Pt(12), base_bold=True)
                after_closing_note = True
        elif qa_speaker_match:
            speaker = qa_speaker_match.group("speaker").strip()
            qa = qa_speaker_match.group("qa").strip()
            body = (qa_speaker_match.group("body") or "").strip()
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.left_indent = Inches(0.2)
            p.paragraph_format.space_after = Pt(8 if qa.upper().startswith("A") else 4)
            _add_run(p, f"{speaker} ", size=Pt(12), bold=True)
            _add_run(p, qa, size=Pt(12), bold=True)
            if body:
                _add_body_runs(p, f" {body}", size=Pt(12))
            after_closing_note = False
            in_signature_block = False
        elif qa_direct_match:
            qa = qa_direct_match.group("qa").strip()
            body = (qa_direct_match.group("body") or "").strip()
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.left_indent = Inches(0.25)
            p.paragraph_format.space_after = Pt(8 if qa.upper().startswith("A") else 4)
            _add_run(p, qa, size=Pt(12), bold=True)
            if body:
                _add_body_runs(p, f" {body}", size=Pt(12))
            after_closing_note = False
            in_signature_block = False
        elif proc_speaker_match:
            prefix = proc_speaker_match.group("prefix").strip()
            body = (proc_speaker_match.group("body") or "").strip()
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            _add_run(p, prefix, size=Pt(12), bold=True)
            if body:
                _add_body_runs(p, f" {body}", size=Pt(12))
            after_closing_note = False
            in_signature_block = False
        else:
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            is_sub_heading = (
                upper.startswith("EXAMINATION-")
                or upper.startswith("CROSS-EXAMINATION")
                or upper.startswith("RE-EXAMINATION")
                or upper.startswith("POINTS FOR DETERMINATION")
                or upper.startswith("FINDINGS")
            )
            _add_body_runs(p, stripped, size=Pt(12), base_bold=is_sub_heading)
            after_closing_note = False
            in_signature_block = False

        prev_was_blank = False

    buffer = BytesIO()
    doc.save(buffer)
    docx_bytes = buffer.getvalue()

    exports_dir = storage.current_path(getattr(storage, "EXPORTS_DIR", EXPORTS_DIR))
    exports_dir.mkdir(parents=True, exist_ok=True)
    stem = safe_filename(f"{case_number}_{title}" if case_number else title)
    revision = 1
    while True:
        out_path = exports_dir / f"{stem}-r{revision}.docx"
        try:
            stream = out_path.open("xb")
        except FileExistsError:
            revision += 1
            continue
        try:
            with stream:
                stream.write(docx_bytes)
        except OSError:
            out_path.unlink(missing_ok=True)
            raise
        return docx_bytes, out_path
