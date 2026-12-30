"""File manager + PDF/image conversions (PyMuPDF only; LibreOffice is not required)."""
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import PIPE, Popen
from types import SimpleNamespace

import pymupdf
import pytest

from backend.files import convert as cv
from backend.files.manager import FileError, FileManager, guess_doc_type, safe_name, x_for
from backend.sessions.store import SessionStore

REPO = Path(__file__).resolve().parent.parent


def pdf_bytes(pages: int, label: str) -> bytes:
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"{label} page {i + 1}")
    return doc.tobytes()


def png_bytes() -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 30), False)
    pix.clear_with(200)
    return pix.tobytes("png")


@pytest.fixture
def fm(env) -> FileManager:
    return FileManager(env)


def test_guess_doc_type_and_safe_name():
    assert guess_doc_type("Jane_Resume_2026.pdf") == "Resume"
    assert guess_doc_type("Parsee_Resume.pdf") == "ParseeResume"
    assert guess_doc_type("cover letter.docx") == "CoverLetter"
    assert guess_doc_type("unofficial-transcript.pdf") == "Transcript"
    assert guess_doc_type("notes.txt") is None
    assert safe_name("a.pdf") == "a.pdf"
    for bad in ("../a.pdf", "x/y.pdf", "..", ""):
        with pytest.raises(FileError):
            safe_name(bad)


def test_add_final_reorder_remove(env, session, fm):
    store = SessionStore(env.applications_abs)
    a = fm.add_input_bytes(session, "My Resume.pdf", pdf_bytes(2, "resume"))
    b = fm.add_input_bytes(session, "Cover Letter.PDF", pdf_bytes(1, "letter"))
    assert (a.index, a.file, a.doc_type, a.pages) == (0, "0_My-Resume.pdf", "Resume", 2)
    assert (b.index, b.file, b.doc_type, b.pages) == (1, "1_Cover-Letter.pdf", "CoverLetter", 1)
    folder = fm.folder(session)

    x = x_for(session, None)
    assert x == "R-12345"
    final = fm.make_final(session, 0, x)
    assert final.file == "Test-Candidate_Resume_R-12345.pdf" and final.from_index == 0
    assert (folder / final.file).exists()
    # Making a final again from the same input replaces it instead of piling up.
    fm.make_final(session, 0, x)
    assert len(session.files.finals) == 1

    fm.reorder(session, [1, 0])
    names = [i.file for i in session.files.inputs]
    assert names == ["0_Cover-Letter.pdf", "1_My-Resume.pdf"]
    assert all((folder / n).exists() for n in names)
    assert session.files.finals[0].from_index == 1  # remapped
    with pytest.raises(FileError):
        fm.reorder(session, [0, 0])

    with pytest.raises(FileError):
        fm.set_doc_type(session, 0, "Letter")
    fm.set_doc_type(session, 0, None)
    with pytest.raises(FileError):
        fm.make_final(session, 0, x)  # no doc type

    fm.remove_input(session, 0)
    assert [i.file for i in session.files.inputs] == ["0_My-Resume.pdf"]
    assert not (folder / "1_My-Resume.pdf").exists()
    assert session.files.finals[0].from_index == 0
    store.save(session)
    assert store.load(session.folder).files.inputs[0].file == "0_My-Resume.pdf"


def test_parsee_resume_final_does_not_bump_resume_final(env, session, fm):
    folder = fm.folder(session)
    fm.add_input_bytes(session, "resume.pdf", pdf_bytes(1, "resume"))
    fm.add_input_bytes(session, "resume for parsee.pdf", pdf_bytes(1, "parsee"))
    assert [i.doc_type for i in session.files.inputs] == ["Resume", "ParseeResume"]
    parsee = fm.make_final(session, 1, "R-12345")
    resume = fm.make_final(session, 0, "R-12345")
    assert parsee.file == "Parsee_Test-Candidate_Resume_R-12345.pdf" and parsee.doc_type == "ParseeResume"
    assert resume.file == "Test-Candidate_Resume_R-12345.pdf"
    assert (folder / parsee.file).exists() and (folder / resume.file).exists()
    fm.make_final(session, 1, "R-12345")  # re-making replaces, still unsuffixed
    assert sorted(f.file for f in session.files.finals) == [parsee.file, resume.file]


def test_combine_and_outputs(env, session, fm):
    fm.add_input_bytes(session, "resume.pdf", pdf_bytes(2, "resume"))
    fm.add_input_bytes(session, "cover.png", png_bytes())
    fm.add_input_bytes(session, "letter.pdf", pdf_bytes(1, "letter"))
    combined = fm.combine(session, [2, 0], "R-12345")
    assert combined.file == "Test-Candidate_R-12345.pdf" and combined.pages == 3
    out = fm.folder(session) / combined.file
    assert pymupdf.open(out)[0].get_text().startswith("letter page 1")  # order honoured

    combined_all = fm.combine(session, None, "R-12345")
    assert combined_all.pages == 4  # png -> one PDF page
    assert fm.untracked(session) == []
    assert fm.missing(session) == []

    fm.delete_output(session, combined_all.file)
    assert session.files.combined is None and not out.exists()
    with pytest.raises(FileError):
        fm.delete_output(session, "nope.pdf")


def test_combine_aes_encrypted_pdf(env, session, fm):
    """AES-encrypted PDFs (e.g. official transcripts with empty user password) merge cleanly."""
    from io import BytesIO
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter()
    for page in PdfReader(BytesIO(pdf_bytes(1, "transcript"))).pages:
        writer.add_page(page)
    writer.encrypt(user_password="", owner_password="owner-secret", algorithm="AES-256")
    buf = BytesIO()
    writer.write(buf)

    fm.add_input_bytes(session, "resume.pdf", pdf_bytes(1, "resume"))
    fm.add_input_bytes(session, "transcript.pdf", buf.getvalue())
    combined = fm.combine(session, None, "R-12345")
    assert combined.pages == 2
    out = fm.folder(session) / combined.file
    assert "transcript page 1" in pymupdf.open(out)[1].get_text()


def test_remove_all_inputs_keeps_finals_and_combined(env, session, fm):
    folder = fm.folder(session)
    fm.add_input_bytes(session, "resume.pdf", pdf_bytes(1, "resume"))
    fm.add_input_bytes(session, "cover letter.pdf", pdf_bytes(1, "cover"))
    final = fm.make_final(session, 0, "R-12345")
    combined = fm.combine(session, None, "R-12345")

    removed = fm.remove_all_inputs(session)
    assert removed == 2
    assert session.files.inputs == []
    assert not (folder / "0_resume.pdf").exists()
    assert not (folder / "1_cover-letter.pdf").exists()
    # Finals and combined PDF stay untouched on disk and in the manifest.
    assert [f.file for f in session.files.finals] == [final.file]
    assert session.files.finals[0].from_index is None
    assert (folder / final.file).exists()
    assert session.files.combined is not None and session.files.combined.file == combined.file
    assert session.files.combined.from_indices == []
    assert (folder / combined.file).exists()
    assert fm.remove_all_inputs(session) == 0


def test_remove_all_files_clears_inputs_finals_and_combined(env, session, fm):
    folder = fm.folder(session)
    fm.add_input_bytes(session, "resume.pdf", pdf_bytes(1, "resume"))
    fm.add_input_bytes(session, "cover letter.pdf", pdf_bytes(1, "cover"))
    final = fm.make_final(session, 0, "R-12345")
    combined = fm.combine(session, None, "R-12345")

    removed = fm.remove_all_files(session)
    assert removed == 4
    assert session.files.inputs == []
    assert session.files.finals == []
    assert session.files.combined is None
    for name in ("0_resume.pdf", "1_cover-letter.pdf", final.file, combined.file):
        assert not (folder / name).exists()
    # Reserved metadata files stay intact.
    assert (folder / "session.json").exists()
    assert (folder / "posting.txt").exists()
    assert fm.remove_all_files(session) == 0


def test_untracked_adopt_and_thumbnail(env, session, fm):
    folder = fm.folder(session)
    (folder / "dropped.pdf").write_bytes(pdf_bytes(1, "dropped"))
    assert fm.untracked(session) == ["dropped.pdf"]
    item = fm.adopt(session, "dropped.pdf")
    assert item.file == "0_dropped.pdf" and fm.untracked(session) == []
    with pytest.raises(FileError):
        fm.adopt(session, "session.json")

    thumb = fm.thumbnail(session, item.file, width=120)
    assert thumb.exists() and pymupdf.Pixmap(thumb).width == 120
    assert fm.thumbnail(session, item.file, width=120) == thumb  # cached


def test_convert_pdf_to_images_and_back(tmp_path: Path, env):
    src = tmp_path / "doc.pdf"
    src.write_bytes(pdf_bytes(2, "doc"))
    outs = cv.convert(src, "png", tmp_path / "out", env.files)
    assert [p.name for p in outs] == ["doc_p1.png", "doc_p2.png"]
    pdf = cv.convert(outs[0], "pdf", tmp_path / "out2", env.files)
    assert len(pdf) == 1 and cv.page_count(pdf[0]) == 1
    with pytest.raises(cv.ConversionError):
        cv.convert(src, "xyz", tmp_path / "out3", env.files)


def test_convert_input_appends_new_inputs(env, session, fm):
    fm.add_input_bytes(session, "resume.pdf", pdf_bytes(2, "resume"))
    added = fm.convert_input(session, 0, "png")
    assert [a.file for a in added] == ["1_resume_p1.png", "2_resume_p2.png"]
    assert all(a.doc_type == "Resume" for a in added)
    src = session.files.inputs[0]
    assert all(a.source_id == src.id and a.converted_format == "png" for a in added)


def test_convert_inserts_after_source_overwrites_per_format_and_blocks_cycles(env, session, fm):
    folder = fm.folder(session)
    a = fm.add_input_bytes(session, "resume.png", png_bytes())
    b = fm.add_input_bytes(session, "transcript.pdf", pdf_bytes(1, "transcript"))

    # Option A: first conversion inserts immediately after its source, shifting later files cleanly.
    conv_pdf = fm.convert_input(session, 0, "pdf")
    assert len(conv_pdf) == 1
    assert [i.file for i in session.files.inputs] == ["0_resume.png", "1_resume.pdf", "2_transcript.pdf"]
    assert session.files.inputs[1].source_id == a.id
    assert session.files.inputs[1].converted_format == "pdf"
    assert session.files.inputs[1].doc_type == "Resume"
    assert session.files.inputs[2].id == b.id

    # Strictly block converting a derived file while its source still exists.
    with pytest.raises(FileError, match="was converted from 0_resume.png"):
        fm.convert_input(session, 1, "png")

    # Drag the converted PDF to the end, then re-convert 0_resume.png -> pdf: overwrites in place!
    pdf_id = session.files.inputs[1].id
    fm.reorder(session, [0, 2, 1])
    assert [i.file for i in session.files.inputs] == ["0_resume.png", "1_transcript.pdf", "2_resume.pdf"]
    overwritten = fm.convert_input(session, 0, "pdf")
    assert len(overwritten) == 1 and overwritten[0].id == pdf_id
    assert [i.file for i in session.files.inputs] == ["0_resume.png", "1_transcript.pdf", "2_resume.pdf"]

    # Deleting the source promotes the derived PDF back to standalone and re-enables conversion.
    fm.remove_input(session, 0)
    assert [i.file for i in session.files.inputs] == ["0_transcript.pdf", "1_resume.pdf"]
    promoted = session.files.inputs[1]
    assert promoted.source_id is None and promoted.converted_format is None
    pngs = fm.convert_input(session, 1, "png")
    assert [p.file for p in pngs] == ["2_resume_p1.png"]
    assert (folder / "2_resume_p1.png").exists()


def test_convert_multipage_png_overwrites_group_in_place(env, session, fm):
    fm.add_input_bytes(session, "doc.pdf", pdf_bytes(2, "doc"))
    fm.add_input_bytes(session, "other.pdf", pdf_bytes(1, "other"))
    first = fm.convert_input(session, 0, "png")
    assert [i.file for i in session.files.inputs] == ["0_doc.pdf", "1_doc_p1.png", "2_doc_p2.png", "3_other.pdf"]
    first_ids = [f.id for f in first]

    # Re-converting to PNG overwrites the same two slots rather than appending two more.
    second = fm.convert_input(session, 0, "png")
    assert [s.id for s in second] == first_ids
    assert [i.file for i in session.files.inputs] == ["0_doc.pdf", "1_doc_p1.png", "2_doc_p2.png", "3_other.pdf"]


def test_convert_all_to_pdf_inserts_in_order_and_skips_derived_and_already_converted(env, session, fm):
    fm.add_input_bytes(session, "a.png", png_bytes())
    fm.add_input_bytes(session, "b.pdf", pdf_bytes(1, "b"))
    fm.add_input_bytes(session, "c.png", png_bytes())
    # Derive a PNG from b.pdf; convert_all_to_pdf must NOT loop it back to PDF.
    fm.convert_input(session, 1, "png")
    assert [i.file for i in session.files.inputs] == ["0_a.png", "1_b.pdf", "2_b_p1.png", "3_c.png"]

    added = fm.convert_all_to_pdf(session)
    assert len(added) == 2
    assert [i.file for i in session.files.inputs] == [
        "0_a.png",
        "1_a.pdf",
        "2_b.pdf",
        "3_b_p1.png",
        "4_c.png",
        "5_c.pdf",
    ]
    # Running again finds nothing left to convert.
    with pytest.raises(FileError, match="No non-PDF"):
        fm.convert_all_to_pdf(session)


def test_remove_inputs_deletes_only_selected_and_promotes_orphans(env, session, fm):
    folder = fm.folder(session)
    fm.add_input_bytes(session, "a.png", png_bytes())
    fm.add_input_bytes(session, "b.pdf", pdf_bytes(1, "b"))
    fm.add_input_bytes(session, "c.pdf", pdf_bytes(1, "c"))
    fm.convert_input(session, 0, "pdf")
    # Inputs: 0_a.png, 1_a.pdf (from 0), 2_b.pdf, 3_c.pdf
    removed = fm.remove_inputs(session, [0, 2])
    assert removed == 2
    assert [i.file for i in session.files.inputs] == ["0_a.pdf", "1_c.pdf"]
    assert session.files.inputs[0].source_id is None
    assert (folder / "0_a.pdf").exists() and (folder / "1_c.pdf").exists()
    assert not (folder / "2_b.pdf").exists() and not (folder / "3_c.pdf").exists()


def test_convert_all_to_pdf_skips_existing_pdfs(env, session, fm):
    fm.add_input_bytes(session, "resume.pdf", pdf_bytes(1, "resume"))
    with pytest.raises(FileError, match="No non-PDF"):
        fm.convert_all_to_pdf(session)

    fm.add_input_bytes(session, "shot.png", png_bytes())
    added = fm.convert_all_to_pdf(session)
    assert len(added) == 1
    assert cv.ext_of(added[0].file) == "pdf"
    # Original PDF + PNG kept; new PDF appended
    assert [i.file for i in session.files.inputs] == [
        "0_resume.pdf",
        "1_shot.png",
        added[0].file,
    ]


def test_office_conversions_run_one_at_a_time(tmp_path: Path, monkeypatch):
    """LibreOffice runs share a profile; overlapping ones fail."""
    running, overlaps, calls = [], [], []

    def fake_run(cmd, **_):
        overlaps.append(bool(running))
        running.append(cmd)
        time.sleep(0.2)
        src, out_dir = Path(cmd[-1]), Path(cmd[cmd.index("--outdir") + 1])
        (out_dir / f"{src.stem}.pdf").write_bytes(pdf_bytes(1, src.stem))
        calls.append(src.name)
        running.pop()
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(cv, "find_soffice", lambda cfg=None: "soffice")
    monkeypatch.setattr(cv.subprocess, "run", fake_run)
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    for f in (a, b):
        f.write_text("x", encoding="utf-8")
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda src: cv.to_pdf(src, tmp_path / "out"), [a, b, a]))
    assert overlaps == [False, False]
    assert sorted(calls) == ["a.txt", "b.txt"]  # the second request for a.txt used the cache


def test_office_conversion_waits_for_other_processes(tmp_path: Path, monkeypatch):
    """A test run and the app share LibreOffice's profile too."""
    monkeypatch.setattr(cv.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(cv, "find_soffice", lambda cfg=None: "soffice")
    monkeypatch.setattr(cv.subprocess, "run", lambda *_, **__: pytest.fail("ran while another process held the profile"))
    hold = (
        "import sys; from pathlib import Path; from backend.filelock import process_lock\n"
        "with process_lock(Path(sys.argv[1]), 5): print('locked', flush=True); sys.stdin.read()"
    )
    child = Popen([sys.executable, "-c", hold, str(tmp_path / "htp_lo_profile.lock")],
                  cwd=REPO, stdin=PIPE, stdout=PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == "locked"
        (tmp_path / "a.txt").write_text("x", encoding="utf-8")
        with pytest.raises(cv.ConversionError, match="busy in another HTP process"):
            cv.office_to_pdf(tmp_path / "a.txt", tmp_path / "out", timeout_s=0.3)
    finally:
        child.stdin.close()
        child.wait(timeout=10)
