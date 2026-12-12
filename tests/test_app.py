"""Automated tests for Court Stenographer Assistant backend and Word export."""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml.ns import qn
from docx.shared import Inches, Pt
from starlette.testclient import TestClient

from app import docx_exporter, gemini_service, legal_formatter, main, storage


class CourtStenographerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp_path = Path(self._tmp.name)
        self._patches = [
            mock.patch.object(storage, "DATA_DIR", tmp_path),
            mock.patch.object(storage, "EXPORTS_DIR", tmp_path / "exports"),
            mock.patch.object(storage, "SETTINGS_FILE", tmp_path / "settings.json"),
            mock.patch.object(storage, "CASES_FILE", tmp_path / "cases.json"),
            mock.patch.object(storage, "DOCUMENTS_FILE", tmp_path / "documents.json"),
            mock.patch.object(storage, "ENV_FILE", tmp_path / ".env"),
            mock.patch.object(docx_exporter, "EXPORTS_DIR", tmp_path / "exports"),
            mock.patch.dict(os.environ, {"GEMINI_API_KEY": "", "GOOGLE_API_KEY": ""}, clear=False),
        ]
        for p in self._patches:
            p.start()
        storage.ensure_storage()
        self.client = TestClient(main.app)

    def tearDown(self) -> None:
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    def test_shorthand_expansion(self) -> None:
        raw = "Ld. counsel for deft. sought time u/s 138 r/w 141 NI Act. Request of Ld. counsel for deft. Matter adj. to 18.12.2026."
        expanded = legal_formatter.expand_shorthand(raw)
        self.assertIn("Learned counsel for Defendant sought", expanded)
        self.assertIn("Learned counsel for Defendant. Matter adjourned to 18.12.2026.", expanded)
        self.assertIn("under Section 138 read with 141", expanded)

    def test_health_and_settings_masking(self) -> None:
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["api_key_configured"])

        r_save = self.client.post(
            "/api/settings",
            json={"gemini_api_key": "AIzaTestSecretKey9876", "court_name": "HIGH COURT OF MADRAS"},
        )
        self.assertEqual(r_save.status_code, 200)
        body = r_save.json()
        self.assertTrue(body["api_key_configured"])
        self.assertEqual(body["api_key_masked"], "AIza••••••••9876")
        self.assertNotIn("AIzaTestSecretKey9876", r_save.text)

    def test_cases_and_documents_crud(self) -> None:
        res_list = self.client.get("/api/cases")
        self.assertEqual(res_list.status_code, 200)
        self.assertEqual(res_list.json()["cases"], [])

        res_add = self.client.post(
            "/api/cases",
            json={
                "case_number": "C.C. No. 55 / 2026",
                "petitioner": "State",
                "respondent": "Arjun Das",
                "next_hearing_date": "2026-12-20",
                "confidential": True,
                "exhibits": "Ex. P-1: FIR\nEx. P-2: Recovery Mahazar",
            },
        )
        self.assertEqual(res_add.status_code, 200)
        created = res_add.json()["case"]
        self.assertEqual(len(created["exhibits"]), 2)
        self.assertTrue(created["confidential"])

        res_doc = self.client.post(
            "/api/documents",
            json={
                "case_id": created["id"],
                "case_number": created["case_number"],
                "doc_type": "Daily Order",
                "title": "Daily Order 20.12.2026",
                "raw_text": "Accused present.",
                "formatted_text": "ORDER\n1. Accused present.",
                "status": "Ready for Judge",
                "confidential": True,
            },
        )
        self.assertEqual(res_doc.status_code, 200)
        doc_id = res_doc.json()["document"]["id"]

        res_docs = self.client.get("/api/documents")
        self.assertEqual(len(res_docs.json()["documents"]), 1)

        self.assertTrue(self.client.delete(f"/api/documents/{doc_id}").json()["ok"])
        self.assertTrue(self.client.delete(f"/api/cases/{created['id']}").json()["ok"])

    def test_offline_transcript_order_and_docx_export(self) -> None:
        r_tr = self.client.post(
            "/api/format-transcript",
            json={
                "raw_text": "PW1 stated u/s 138 NI Act that cheque was dishonoured.",
                "transcript_style": "deposition",
                "meta": {
                    "court_name": "Judicial Magistrate Court I",
                    "case_number": "C.C. No. 12 / 2026",
                    "petitioner": "Meena",
                    "respondent": "Ravi",
                    "confidential": True,
                },
            },
        )
        self.assertEqual(r_tr.status_code, 200)
        tr_text = r_tr.json()["formatted_text"]
        self.assertIn("DEPOSITION OF WITNESS", tr_text)
        self.assertNotIn("R.O. & A.C.", tr_text)
        self.assertNotIn("Sworn on oath", tr_text)
        self.assertIn("u/s 138", tr_text)

        r_ord = self.client.post(
            "/api/draft-document",
            json={
                "doc_type": "Daily Order",
                "dictated_text": "Heard Ld. counsel. Matter adj. to 22.12.2026.",
                "meta": {"case_number": "C.C. No. 12 / 2026", "confidential": True},
            },
        )
        self.assertEqual(r_ord.status_code, 200)
        ord_text = r_ord.json()["draft_text"]
        self.assertIn("ORDER", ord_text)
        self.assertIn("Learned counsel", ord_text)

        r_docx = self.client.post(
            "/api/export-docx",
            json={
                "content_text": ord_text,
                "title": "Daily_Order",
                "case_number": "C.C. No. 12 / 2026",
                "confidential": True,
            },
        )
        self.assertEqual(r_docx.status_code, 200)
        doc = Document(io.BytesIO(r_docx.content))
        all_text = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("ORDER", all_text)
        self.assertIn("CONFIDENTIAL", doc.sections[0].header.paragraphs[0].text)

    def test_gemini_missing_key_graceful(self) -> None:
        res_key = gemini_service.test_api_key("")
        self.assertFalse(res_key["ok"])
        res_audio = gemini_service.transcribe_audio_file("", Path("missing.wav"))
        self.assertFalse(res_audio["ok"])
        self.assertIn("Settings", res_audio["error"])

    def test_static_pages_served(self) -> None:
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/static/styles.css").status_code, 200)
        self.assertEqual(self.client.get("/static/app.js").status_code, 200)

    def test_custom_abbreviations_persistence_and_expansion(self) -> None:
        r_get_init = self.client.get("/api/settings")
        self.assertEqual(r_get_init.status_code, 200)
        self.assertEqual(r_get_init.json()["custom_abbreviations"], [])

        r_save = self.client.post(
            "/api/settings",
            json={
                "custom_abbreviations": [
                    {"short": " p/c ", "full": " perused the case file "},
                    {"short": "P/C", "full": "perused the complete record"},
                    {"short": "h/o", "full": "heard on"},
                    {"short": "", "full": "ignored"},
                    {"short": "empty_full", "full": "   "},
                ]
            },
        )
        self.assertEqual(r_save.status_code, 200)
        saved = r_save.json()["custom_abbreviations"]
        self.assertEqual(
            saved,
            [
                {"short": "P/C", "full": "perused the complete record"},
                {"short": "h/o", "full": "heard on"},
            ],
        )

        r_get_after = self.client.get("/api/settings")
        self.assertEqual(r_get_after.status_code, 200)
        self.assertEqual(r_get_after.json()["custom_abbreviations"], saved)

        raw = "P/C and h/o maintainability u/s 138 NI Act. Matter adj."
        expanded = legal_formatter.expand_shorthand(raw, custom_abbreviations=saved)
        self.assertIn("perused the complete record and heard on maintainability", expanded)
        self.assertIn("under Section 138 NI Act. Matter adjourned.", expanded)

        # Default signature expand_shorthand(text) remains backward-compatible
        self.assertEqual(
            legal_formatter.expand_shorthand("Matter adj."),
            "Matter adjourned.",
        )

    def test_expand_shorthand_endpoint_and_formatting_integration(self) -> None:
        self.client.post(
            "/api/settings",
            json={
                "custom_abbreviations": [
                    {"short": "c/c", "full": "certified copy"},
                    {"short": "s.o.p.", "full": "statement of objections"},
                ]
            },
        )

        r_exp = self.client.post(
            "/api/expand-shorthand",
            json={"text": "Ld. counsel filed c/c and s.o.p. u/s 138 r/w 141 NI Act."},
        )
        self.assertEqual(r_exp.status_code, 200)
        body = r_exp.json()
        self.assertTrue(body["ok"])
        self.assertEqual(
            body["expanded_text"],
            "Learned counsel filed certified copy and statement of objections under Section 138 read with 141 NI Act.",
        )

        r_empty = self.client.post("/api/expand-shorthand", json={"text": ""})
        self.assertEqual(r_empty.status_code, 200)
        self.assertEqual(r_empty.json(), {"ok": True, "expanded_text": ""})

        r_tr = self.client.post(
            "/api/format-transcript",
            json={
                "raw_text": "Counsel submitted c/c today.",
                "transcript_style": "hearing",
                "meta": {"case_number": "O.S. No. 20 / 2026"},
            },
        )
        self.assertEqual(r_tr.status_code, 200)
        self.assertIn("c/c", r_tr.json()["formatted_text"])

        r_ord = self.client.post(
            "/api/draft-document",
            json={
                "doc_type": "Daily Order",
                "dictated_text": "Filed c/c and s.o.p. today.",
                "meta": {"case_number": "O.S. No. 20 / 2026"},
            },
        )
        self.assertEqual(r_ord.status_code, 200)
        ord_text = r_ord.json()["draft_text"]
        self.assertIn("certified copy", ord_text)
        self.assertIn("statement of objections", ord_text)

    def test_case_exhibits_endpoint(self) -> None:
        res_case = self.client.post(
            "/api/cases",
            json={
                "case_number": "O.S. No. 77 / 2026",
                "petitioner": "Lakshmi",
                "respondent": "Karthik",
                "exhibits": ["Ex. P-1: Agreement"],
            },
        )
        self.assertEqual(res_case.status_code, 200)
        case_id = res_case.json()["case"]["id"]

        r_add = self.client.post(
            f"/api/cases/{case_id}/exhibits",
            json={"exhibit": "  Ex. P-2: Bank Passbook  "},
        )
        self.assertEqual(r_add.status_code, 200)
        self.assertTrue(r_add.json()["ok"])
        self.assertEqual(
            r_add.json()["case"]["exhibits"],
            ["Ex. P-1: Agreement", "Ex. P-2: Bank Passbook"],
        )

        # Case-insensitive duplicate and blank exhibits should not create duplicates
        r_dup = self.client.post(
            f"/api/cases/{case_id}/exhibits",
            json={"exhibit": "ex. p-2: bank passbook"},
        )
        self.assertEqual(r_dup.status_code, 200)
        self.assertEqual(len(r_dup.json()["case"]["exhibits"]), 2)

        r_blank = self.client.post(
            f"/api/cases/{case_id}/exhibits",
            json={"exhibit": "   "},
        )
        self.assertEqual(r_blank.status_code, 200)
        self.assertEqual(len(r_blank.json()["case"]["exhibits"]), 2)

        r_missing = self.client.post(
            "/api/cases/nonexistent-case-id/exhibits",
            json={"exhibit": "Ex. P-3: Receipt"},
        )
        self.assertEqual(r_missing.status_code, 404)
        self.assertFalse(r_missing.json()["ok"])

    def test_health_counts_custom_abbreviations_and_pending_review(self) -> None:
        r0 = self.client.get("/api/health")
        self.assertEqual(r0.status_code, 200)
        h0 = r0.json()
        self.assertEqual(h0["custom_abbreviations_count"], 0)
        self.assertEqual(h0["pending_review_count"], 0)

        self.client.post(
            "/api/settings",
            json={
                "custom_abbreviations": [
                    {"short": "n/d", "full": "next date"},
                    {"short": "f/o", "full": "for orders"},
                ]
            },
        )
        for idx, status in enumerate(["Draft", "Needs Proofread", "Ready for Judge", "Signed & Sealed"]):
            self.client.post(
                "/api/documents",
                json={
                    "title": f"Record {idx}",
                    "status": status,
                    "formatted_text": "Test content",
                },
            )

        r1 = self.client.get("/api/health")
        self.assertEqual(r1.status_code, 200)
        h1 = r1.json()
        self.assertEqual(h1["custom_abbreviations_count"], 2)
        self.assertEqual(h1["document_count"], 4)
        self.assertEqual(h1["pending_review_count"], 2)

    def test_docx_footer_qa_roac_and_signatures(self) -> None:
        transcript_text = "\n".join(
            [
                "IN THE COURT OF THE JUDICIAL MAGISTRATE, CHENNAI",
                "C.C. No. 88 / 2026",
                "DEPOSITION OF WITNESS",
                "Q. When was the promissory note executed?",
                "A. On 12.01.2025 in the presence of witnesses.",
                "COUNSEL FOR PETITIONER: Q1. Did you issue any notice?",
                "WITNESS (PW-1): A1. Yes, Ex. P-1 notice was issued.",
                "A. B. Sundaram appeared as Advocate for Respondent.",
                "(Read over to the witness and admitted to be correct — R.O. & A.C.)",
                "",
                "Signature of Witness                    Presiding Officer / Hon'ble Judge",
            ]
        )

        r_docx = self.client.post(
            "/api/export-docx",
            json={
                "content_text": transcript_text,
                "title": "Deposition_PW1",
                "case_number": "C.C. No. 88 / 2026",
                "confidential": False,
            },
        )
        self.assertEqual(r_docx.status_code, 200)
        doc = Document(io.BytesIO(r_docx.content))

        # Verify right-aligned footer with case number and Word PAGE field
        footer_para = doc.sections[0].footer.paragraphs[0]
        self.assertEqual(footer_para.alignment, WD_ALIGN_PARAGRAPH.RIGHT)
        self.assertIn("C.C. No. 88 / 2026  |  Page ", footer_para.text)
        fld_elems = footer_para._p.findall(f".//{qn('w:fldSimple')}")
        self.assertTrue(any(el.get(qn("w:instr")) == "PAGE" for el in fld_elems))

        # Verify footer without case number falls back to "Page " + PAGE field
        no_case_bytes, _ = docx_exporter.create_court_docx_bytes("ORDER\n1. Adjourned.", title="Plain_Order")
        no_case_doc = Document(io.BytesIO(no_case_bytes))
        no_case_footer = no_case_doc.sections[0].footer.paragraphs[0]
        self.assertEqual(no_case_footer.text, "Page ")
        no_case_flds = no_case_footer._p.findall(f".//{qn('w:fldSimple')}")
        self.assertTrue(any(el.get(qn("w:instr")) == "PAGE" for el in no_case_flds))

        by_text = {p.text: p for p in doc.paragraphs if p.text.strip()}

        # Direct Q./A. paragraphs have bold prefix and indent
        q_para = by_text["Q. When was the promissory note executed?"]
        self.assertEqual(q_para.paragraph_format.left_indent, Inches(0.25))
        self.assertEqual(q_para.runs[0].text, "Q.")
        self.assertTrue(q_para.runs[0].bold)
        self.assertFalse(q_para.runs[1].bold)

        a_para = by_text["A. On 12.01.2025 in the presence of witnesses."]
        self.assertEqual(a_para.paragraph_format.left_indent, Inches(0.25))
        self.assertEqual(a_para.runs[0].text, "A.")
        self.assertTrue(a_para.runs[0].bold)

        # Speaker-prefixed Q./A. paragraphs keep both speaker and Q./A. bold
        sp_q = by_text["COUNSEL FOR PETITIONER: Q1. Did you issue any notice?"]
        self.assertEqual(sp_q.paragraph_format.left_indent, Inches(0.2))
        self.assertEqual(sp_q.runs[0].text, "COUNSEL FOR PETITIONER: ")
        self.assertTrue(sp_q.runs[0].bold)
        self.assertEqual(sp_q.runs[1].text, "Q1.")
        self.assertTrue(sp_q.runs[1].bold)
        self.assertFalse(sp_q.runs[2].bold)

        # Initials like "A. B. Sundaram" should not be treated as a Q/A answer line
        init_para = by_text["A. B. Sundaram appeared as Advocate for Respondent."]
        self.assertIsNone(init_para.paragraph_format.left_indent)
        self.assertFalse(init_para.runs[0].bold)

        # R.O. & A.C. line is italicized with clean spacing
        roac_para = by_text["(Read over to the witness and admitted to be correct — R.O. & A.C.)"]
        self.assertTrue(roac_para.runs[0].italic)
        self.assertEqual(roac_para.paragraph_format.space_before, Pt(12))
        self.assertEqual(roac_para.paragraph_format.space_after, Pt(16))

        # Two-column signature line uses a right-aligned tab stop and bold text
        sig_para = next(p for p in doc.paragraphs if "Signature of Witness" in p.text)
        self.assertIn("\t", sig_para.text)
        self.assertTrue(sig_para.runs[0].bold)
        self.assertTrue(any(ts.alignment == WD_TAB_ALIGNMENT.RIGHT for ts in sig_para.paragraph_format.tab_stops))

    def test_judge_first_settings_defaults_and_case_records(self) -> None:
        r_set = self.client.get("/api/settings")
        self.assertEqual(r_set.status_code, 200)
        settings = r_set.json()
        self.assertEqual(settings["default_capture_mode"], "SMART")
        self.assertEqual(settings["default_language"], "en-IN")
        for field in ("judge_designation", "judge_name", "court_name"):
            self.assertEqual(settings[field], "")

        r_upd = self.client.post(
            "/api/settings",
            json={
                "judge_designation": "Principal District Judge",
                "default_language": "hi-IN",
            },
        )
        self.assertEqual(r_upd.status_code, 200)
        self.assertEqual(r_upd.json()["judge_designation"], "Principal District Judge")
        self.assertEqual(r_upd.json()["default_language"], "hi-IN")

        r_case = self.client.post(
            "/api/cases",
            json={
                "case_number": "W.P. No. 402 / 2026",
                "petitioner": "K. Meenakshi",
                "respondent": "State of Tamil Nadu",
                "next_hearing_date": "2026-12-22",
                "hearing_time": "10:30 AM",
                "file_index": "01.12.2026 | Writ Petition Affidavit | 1-24",
                "chambers_notes": "05.12.2026 | Check maintainability under Article 226",
            },
        )
        self.assertEqual(r_case.status_code, 200)
        created = r_case.json()["case"]
        self.assertEqual(created["hearing_time"], "10:30 AM")
        self.assertEqual(
            created["file_index"],
            [{"date": "01.12.2026", "description": "Writ Petition Affidavit", "pages": "1-24"}],
        )
        self.assertEqual(
            created["chambers_notes"],
            [{"date": "05.12.2026", "note": "Check maintainability under Article 226"}],
        )

        cid = created["id"]
        r_idx = self.client.post(
            f"/api/cases/{cid}/file-index",
            json={"date": "06.12.2026", "description": "Counter Affidavit", "pages": "25-40"},
        )
        self.assertEqual(r_idx.status_code, 200)
        self.assertEqual(len(r_idx.json()["case"]["file_index"]), 2)
        # Duplicate is ignored
        r_idx_dup = self.client.post(
            f"/api/cases/{cid}/file-index",
            json={"date": "06.12.2026", "description": "counter affidavit", "pages": "25-40"},
        )
        self.assertEqual(len(r_idx_dup.json()["case"]["file_index"]), 2)

        r_note = self.client.post(
            f"/api/cases/{cid}/chambers-notes",
            json={"date": "06.12.2026", "note": "Verify stay order compliance"},
        )
        self.assertEqual(r_note.status_code, 200)
        self.assertEqual(len(r_note.json()["case"]["chambers_notes"]), 2)

        self.assertEqual(
            self.client.post(
                "/api/cases/missing-id/file-index",
                json={"date": "06.12.2026", "description": "Test", "pages": "1"},
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                "/api/cases/missing-id/chambers-notes",
                json={"date": "06.12.2026", "note": "Test"},
            ).status_code,
            404,
        )

    def test_judge_dictation_doc_types_layout_and_please_confirm(self) -> None:
        meta = {
            "court_name": "Principal District and Sessions Judge, Chennai",
            "case_number": "O.S. No. 201 / 2026",
            "petitioner": "A. Raman",
            "respondent": "B. Sundar",
            "judge_name": "Hon'ble Tmt. S. Kavitha",
            "judge_designation": "Principal District Judge",
            "hearing_date": "06.12.2026",
        }
        for doc_type in ("ORDER", "INTERIM ORDER", "JUDGMENT", "NOTICE", "LETTER"):
            r = self.client.post(
                "/api/draft-document",
                json={
                    "doc_type": doc_type,
                    "dictated_text": "Heard Ld. counsel. Perused the I.A. filed u/s 151 CPC for [____: relief sought]. Matter adj. to [____: next date].",
                    "meta": meta,
                },
            )
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertTrue(body["ok"])
            text = body["draft_text"]
            self.assertIn("IN THE COURT OF PRINCIPAL DISTRICT AND SESSIONS JUDGE, CHENNAI", text)
            self.assertIn("O.S. No. 201 / 2026", text)
            self.assertIn("A. Raman ... Petitioner / Plaintiff", text)
            self.assertIn("\nversus\n", text)
            self.assertIn("B. Sundar ... Respondent / Defendant", text)
            self.assertIn(f"\n{doc_type}\n", text)
            self.assertIn("Dated: 06.12.2026", text)
            if doc_type == "NOTICE":
                self.assertIn("1. To, [____: Recipient Name & Address]", text)
                self.assertIn("2. Heard Learned counsel. Perused the I.A. filed under Section 151 CPC", text)
                self.assertIn("3. Matter adjourned to [____: next date].", text)
                self.assertNotIn("Seal of this Court", text)
                self.assertNotIn("in default of your appearance", text)
            elif doc_type == "LETTER":
                self.assertIn("1. To: [____: Recipient Officer / Registry / Department] (Ref: O.S. No. 201 / 2026)", text)
                self.assertIn("2. Heard Learned counsel. Perused the I.A. filed under Section 151 CPC", text)
                self.assertIn("3. Matter adjourned to [____: next date].", text)
                self.assertNotIn("pronounced by me", text)
            else:
                self.assertIn("1. Heard Learned counsel. Perused the I.A. filed under Section 151 CPC", text)
                self.assertIn("2. Matter adjourned to [____: next date].", text)
                self.assertNotIn("pronounced by me", text)
            self.assertIn("Sd/-\nHon'ble Tmt. S. Kavitha\nPrincipal District Judge", text)
            self.assertIn("[____: relief sought]", body["please_confirm"])
            self.assertIn("[____: next date]", body["please_confirm"])

    def test_proceedings_and_proofread_modes_with_changes_and_decisions(self) -> None:
        raw = (
            "judge: Call the witness [witness sworn in].\n"
            "counsel for petitioner: q: Did you sign Ex. P-1 u/s 138 NI Act?\n"
            "witness: a: Yes, on [unclear: 14.03.2021?] [inaudible] [confirm]."
        )
        r_proc = self.client.post(
            "/api/format-transcript",
            json={
                "raw_text": raw,
                "transcript_style": "proceedings",
                "meta": {
                    "court_name": "Judicial Magistrate Court I",
                    "case_number": "C.C. No. 99 / 2026",
                    "petitioner": "State",
                    "respondent": "M. Kumar",
                    "hearing_date": "06.12.2026",
                },
            },
        )
        self.assertEqual(r_proc.status_code, 200)
        proc = r_proc.json()
        self.assertTrue(proc["ok"])
        fmt = proc["formatted_text"]
        self.assertIn("RECORD OF COURT PROCEEDINGS", fmt)
        self.assertIn("JUDGE: Call the witness [witness sworn in].", fmt)
        self.assertIn("COUNSEL FOR PETITIONER: q: Did you sign Ex. P-1 u/s 138 NI Act?", fmt)
        self.assertIn("WITNESS: a: Yes, on [unclear: 14.03.2021?] [inaudible] [confirm].", fmt)
        self.assertTrue(fmt.endswith("-- End of record --"))
        self.assertTrue(proc["changes_made"])
        self.assertEqual(proc["needs_decision"], ["[unclear: 14.03.2021?]", "[inaudible]", "[confirm]"])

        r_proof = self.client.post(
            "/api/format-transcript",
            json={
                "raw_text": "judge: Heard Ld. counsel on appln. for Rs. [____: amount] [sic].",
                "transcript_style": "proofread",
            },
        )
        self.assertEqual(r_proof.status_code, 200)
        proof = r_proof.json()
        self.assertNotIn("RECORD OF COURT PROCEEDINGS", proof["formatted_text"])
        self.assertNotIn("-- End of record --", proof["formatted_text"])
        self.assertIn("JUDGE: Heard Learned counsel on Application", proof["formatted_text"])
        self.assertEqual(proof["needs_decision"], ["[____: amount]", "[sic]"])

    def test_multilanguage_translation_and_bns_non_conversion(self) -> None:
        self.assertEqual(gemini_service.normalize_language_code("en-IN"), "en-IN")
        self.assertEqual(gemini_service.normalize_language_code("hi-in"), "hi-IN")
        self.assertEqual(gemini_service.normalize_language_code("te-IN"), "te-IN")
        self.assertEqual(gemini_service.normalize_language_code("auto"), "auto")

        # Offline shorthand never converts BNS/IPC, BNSS/CrPC, or BSA/Evidence Act
        statute_text = "Offence u/s 420 IPC r/w 318 BNS, bail u/s 438 CrPC and 482 BNSS, Ex. under BSA and Evidence Act."
        expanded = legal_formatter.expand_shorthand(statute_text)
        for token in ("IPC", "BNS", "CrPC", "BNSS", "BSA", "Evidence Act"):
            self.assertIn(token, expanded)

        # Skill & workspace rules enforce strict BNS/BNSS/BSA non-conversion
        root_dir = Path(__file__).resolve().parent.parent
        agents_text = (root_dir / "AGENTS.md").read_text(encoding="utf-8")
        skill_text = (root_dir / ".agents" / "skills" / "court-stenographer" / "SKILL.md").read_text(encoding="utf-8")
        for doc_txt in (agents_text, skill_text):
            self.assertIn("Never convert one to the other yourself", doc_txt)
            self.assertIn("-- End of record --", doc_txt)
            self.assertIn("Sd/-", doc_txt)

        captured_calls: list[dict[str, object]] = []

        class FakeInteractions:
            def create(self, **kwargs):
                captured_calls.append(kwargs)
                return mock.Mock(
                    output_text='{"draft_text": "ORDER\\n1. आदेश पारित किया गया।\\n\\n--- TRANSLATION (English) ---\\nOrder passed.", "please_confirm": ["[____: date]"]}'
                )

        fake_client = mock.Mock()
        fake_client.interactions = FakeInteractions()
        fake_client.files.upload.return_value = mock.Mock(uri="files/123", mime_type="audio/wav", name="files/123")

        with mock.patch.object(gemini_service.genai, "Client", return_value=fake_client):
            res_hi = gemini_service.draft_judicial_document(
                "fake-key",
                "ORDER",
                "आदेश सुनाया गया",
                meta={"case_number": "C.C. 1/2026"},
                language_code="hi-IN",
                translate_to="",
            )
            self.assertTrue(res_hi["ok"])
            sys_prompt_hi = str(captured_calls[-1]["system_instruction"])
            self.assertIn("Hindi (Devanagari script)", sys_prompt_hi)
            self.assertIn("Do NOT include any translation section", sys_prompt_hi)
            self.assertIn(gemini_service.BNS_NON_CONVERSION_RULE, sys_prompt_hi)

            res_te_tr = gemini_service.draft_judicial_document(
                "fake-key",
                "ORDER",
                "విచారణ వాయిదా",
                meta={"case_number": "C.C. 2/2026"},
                language_code="te-IN",
                translate_to="English",
            )
            self.assertTrue(res_te_tr["ok"])
            sys_prompt_te = str(captured_calls[-1]["system_instruction"])
            self.assertIn("Telugu (Telugu script)", sys_prompt_te)
            self.assertIn("--- TRANSLATION (English) ---", sys_prompt_te)
            self.assertIn("[____: Hearing date]", res_te_tr["please_confirm"])

            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp_audio:
                tmp_audio.write(b"RIFF0000WAVE")
                tmp_audio_path = Path(tmp_audio.name)
            try:
                gemini_service.transcribe_audio_file("fake-key", tmp_audio_path, language_code="auto")
                auto_cfg = captured_calls[-1]["generation_config"]["transcription_config"]
                self.assertEqual(auto_cfg["language_codes"], [])

                gemini_service.transcribe_audio_file("fake-key", tmp_audio_path, language_code="te-IN")
                te_cfg = captured_calls[-1]["generation_config"]["transcription_config"]
                self.assertEqual(te_cfg["language_codes"], ["te-IN"])
            finally:
                tmp_audio_path.unlink(missing_ok=True)

    def test_revisions_and_rejected_cross_case_saves(self):
        first = storage.save_document({"case_id": "A", "raw_text": "Original"})
        for overrides in ({"case_id": "B"}, {"revision": 0}):
            result = self.client.post("/api/documents", json={**first, **overrides})
            self.assertEqual(result.status_code, 409)
        second = storage.save_document({**first, "raw_text": "Corrected"})
        self.assertEqual(second["revision"], 2)
        versions = self.client.get("/api/revisions", params={"id": first["id"]}).json()["versions"]
        self.assertEqual([v["raw_text"] for v in versions], ["Corrected", "Original"])
        backup = storage.document_backups()[0]
        storage.DOCUMENTS_FILE.write_bytes(b"broken")
        self.assertEqual(self.client.post("/api/documents", json=second).status_code, 503)
        self.assertEqual(self.client.post("/api/revisions", json={"name":backup.name}).status_code, 200)
        self.assertEqual(storage.list_documents(), [second])

    def test_draft_isolation_and_conflict(self):
        uri = "/api/workspace?case=one"
        draft = {"values":{"order-dictation-input":"Practice"}}
        self.assertEqual(self.client.post(uri,json=draft).status_code, 200)
        self.assertEqual(self.client.post(uri,json=draft).status_code, 409)
        self.assertEqual(self.client.get(uri).json()["values"],draft["values"])
        self.assertEqual(self.client.get("/api/workspace?case=two").json(), {})

    def test_protected_registers_and_idle_lock(self):
        from app import protection
        self.addCleanup(protection.sessions.clear)
        self.addCleanup(protection.failed_attempts.clear)
        self.addCleanup(setattr, protection, "key", None)
        storage.save_document({"raw_text":"Private fixture"})
        self.client.post("/api/clips?case=A", content=b"Private fixture")
        credentials = {"pin":"Test pin 123"}
        self.assertEqual(self.client.post("/api/access",json={**credentials,"action":"enable"}).status_code,200)
        for path in storage.DATA_DIR.rglob("*"):
            if path.is_file() and path.name != "lock.json":
                self.assertTrue(path.read_bytes().startswith(protection.MAGIC))
        self.client.post("/api/access",json={"action":"lock"})
        self.assertEqual(self.client.get("/api/documents").status_code,401)
        self.assertEqual(self.client.get("/api/clips?case=A").status_code,401)
        self.assertEqual(self.client.post("/api/access",json={"pin":"wrong"}).status_code,403)
        self.assertEqual(self.client.post("/api/access",json=credentials).status_code,200)
        self.assertEqual(self.client.get("/api/documents").json()["documents"][0]["raw_text"],"Private fixture")
        with mock.patch.object(protection,"IDLE",0):
            self.assertEqual(self.client.get("/api/documents").status_code,401)

    def test_template_and_no_assumed_pronouncement(self):
        text = legal_formatter.build_template_offline("LETTER","Test.",{"heading":"Registry"})
        self.assertTrue(text.startswith("Registry"))
        self.assertIn("Yours faithfully,\nSd/-",text)
        self.assertNotIn("pronounced",text)
        self.assertIn("Confirm closing", legal_formatter.build_template_offline("ORDER","Test."))

    def test_register_recovery(self) -> None:
        case = storage.save_case({"case_number": "Recovery fixture"})
        backup = storage.case_backups()[0]
        for damaged in (b"{", b"{}", b"[null]", b"\\xff"):
            storage.CASES_FILE.write_bytes(damaged)
            response = self.client.post("/api/cases", json={"case_number": "Other"})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(storage.CASES_FILE.read_bytes(), damaged)
        restored = self.client.post("/api/cases/restore", json={"backup": backup.name})
        self.assertEqual(restored.status_code, 200)
        self.assertEqual(self.client.post("/api/cases/restore", json={"backup": backup.name}).status_code, 409)
        self.assertEqual(storage.list_cases(), [case])
        self.assertEqual(next(storage.DATA_DIR.glob("cases-before-restore-*")).read_bytes(), damaged)

    def test_private_processing_and_verbatim_record(self) -> None:
        self.client.post("/api/settings", json={"gemini_api_key": "test-key", "local_only": True})
        with mock.patch.object(gemini_service.genai, "Client") as cloud:
            for endpoint in ("settings/test-key", "transcribe-audio"):
                self.assertEqual(self.client.post("/api/" + endpoint, json={}).status_code, 403)
            with self.client.websocket_connect("/ws/live-transcribe") as socket:
                socket.send_json({"type": "init"})
                self.assertEqual(socket.receive()["code"], 1008)
            raw = "WITNESS: The page says u/s."
            for style in ("proofread", "proceedings", "deposition"):
                result = self.client.post("/api/format-transcript", json={
                    "raw_text": raw, "transcript_style": style,
                }).json()
                self.assertTrue(result["ok"])
                if style != "proofread":
                    self.assertIn(raw, result["formatted_text"])
            draft = self.client.post("/api/draft-document", json={"dictated_text": "Heard."}).json()
            self.assertIn("Dated: [____: Hearing date]", draft["draft_text"])
            self.assertIn("[____: Hearing date]", draft["please_confirm"])
            self.assertEqual(storage.save_document({})["hearing_date"], "")
            cloud.assert_not_called()
            storage.update_settings({"local_only": False})
            record = self.client.post("/api/format-transcript", json={"raw_text": raw}).json()
            self.assertIn(raw, record["formatted_text"])
            cloud.assert_not_called()

    def test_unicode_export_revisions(self) -> None:
        from urllib.parse import unquote

        for title in ("आदेश", "ఉత్తర్వు"):
            for revision in (1, 2):
                result = self.client.post("/api/export-docx", json={
                    "title": title, "content_text": str(revision),
                })
                self.assertEqual(result.status_code, 200)
                name = f"{title}-r{revision}.docx"
                self.assertIn(name, unquote(result.headers["content-disposition"]))
            for revision in (1, 2):
                doc = Document(storage.EXPORTS_DIR / f"{title}-r{revision}.docx")
                self.assertEqual(doc.paragraphs[0].text, str(revision))

    def test_export_text_and_judge_first_docx_elements(self) -> None:
        r_empty = self.client.post("/api/export-text", json={"content_text": "   "})
        self.assertEqual(r_empty.status_code, 400)

        sample_text = "\n".join(
            [
                "IN THE COURT OF THE PRINCIPAL DISTRICT JUDGE, CHENNAI",
                "O.S. No. 55 / 2026",
                "A. Kumar ... Petitioner / Plaintiff",
                "versus",
                "B. Devi ... Respondent / Defendant",
                "INTERIM ORDER",
                "Dated: 06.12.2026",
                "JUDGE: Heard counsel. Post for counter on [____: next date].",
                "Sd/-",
                "Hon'ble Judge",
                "Principal District Judge",
                "-- End of record --",
            ]
        )

        r_txt = self.client.post(
            "/api/export-text",
            json={
                "content_text": sample_text,
                "title": "Interim_Order",
                "case_number": "O.S. No. 55 / 2026",
            },
        )
        self.assertEqual(r_txt.status_code, 200)
        self.assertTrue(r_txt.headers["content-type"].startswith("text/plain"))
        self.assertIn(".txt", r_txt.headers["content-disposition"])
        self.assertIn("INTERIM ORDER", r_txt.content.decode("utf-8"))

        r_docx = self.client.post(
            "/api/export-docx",
            json={
                "content_text": sample_text,
                "title": "Interim_Order",
                "case_number": "O.S. No. 55 / 2026",
                "confidential": False,
            },
        )
        self.assertEqual(r_docx.status_code, 200)
        doc = Document(io.BytesIO(r_docx.content))
        by_text = {p.text: p for p in doc.paragraphs if p.text.strip()}

        self.assertEqual(by_text["versus"].alignment, WD_ALIGN_PARAGRAPH.CENTER)
        self.assertTrue(by_text["versus"].runs[0].bold)
        self.assertEqual(by_text["INTERIM ORDER"].alignment, WD_ALIGN_PARAGRAPH.CENTER)
        self.assertTrue(by_text["INTERIM ORDER"].runs[0].underline)

        judge_line = by_text["JUDGE: Heard counsel. Post for counter on [____: next date]."]
        self.assertEqual(judge_line.runs[0].text, "JUDGE:")
        self.assertTrue(judge_line.runs[0].bold)
        self.assertTrue(any(r.text == "[____: next date]" and r.bold for r in judge_line.runs))

        self.assertEqual(by_text["Sd/-"].alignment, WD_ALIGN_PARAGRAPH.RIGHT)
        self.assertTrue(by_text["Sd/-"].runs[0].bold)
        self.assertEqual(by_text["Hon'ble Judge"].alignment, WD_ALIGN_PARAGRAPH.RIGHT)
        self.assertEqual(by_text["Principal District Judge"].alignment, WD_ALIGN_PARAGRAPH.RIGHT)
        self.assertEqual(by_text["-- End of record --"].alignment, WD_ALIGN_PARAGRAPH.CENTER)
        self.assertTrue(by_text["-- End of record --"].runs[0].italic)


if __name__ == "__main__":
    unittest.main()
