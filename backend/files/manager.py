"""Per-application file operations: inputs, finals, combined PDF, thumbnails.

Everything lives inside the application folder:
  {count}_<name>.<ext>              inputs (display order == count)
  {Candidate}_{DocType}_{X}.<ext>   finals (copies of inputs, renamed; ParseeResume -> Parsee_{Candidate}_Resume_{X})
  {Candidate}_{X}.pdf               combined PDF
  .converted/                       PDF cache for non-PDF inputs
  .thumbs/                          first-page thumbnails
The manifest is ``session.files``; this module keeps disk and manifest in sync.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path
from uuid import uuid4

from ..config import Settings
from ..naming import DOC_TYPES, combined_file_name, final_file_name, input_file_name, x_token
from ..sessions.models import CombinedFile, FinalFile, InputFile, Session, utc_now
from ..sessions.store import POSTING_FILE, SESSION_FILE
from . import convert as cv
from .combine import merge_pdfs
from .trash import discard

log = logging.getLogger("htp.files")

CONVERTED_DIR = ".converted"
THUMBS_DIR = ".thumbs"
ANSWERS_FILE = "answers.md"
RESERVED = {SESSION_FILE, POSTING_FILE, ANSWERS_FILE}

_DOC_TYPE_HINTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"parsee", re.I), "ParseeResume"),  # before Resume: "parsee_resume.pdf"
    (re.compile(r"cover[\s_-]*letter|coverletter|\bcl\b|cover", re.I), "CoverLetter"),
    (re.compile(r"resume|résumé|\bcv\b|curriculum", re.I), "Resume"),
    (re.compile(r"transcript|grades|marks", re.I), "Transcript"),
    (re.compile(r"portfolio|showcase", re.I), "Portfolio"),
    (re.compile(r"referen", re.I), "References"),
)


class FileError(ValueError):
    pass


def guess_doc_type(name: str) -> str | None:
    for pat, doc in _DOC_TYPE_HINTS:
        if pat.search(name):
            return doc
    return None


def safe_name(name: str) -> str:
    """Reject anything that is not a plain file name inside the folder."""
    if not name or name in (".", "..") or "/" in name or "\\" in name or name != Path(name).name:
        raise FileError(f"Invalid file name {name!r}")
    return name


class FileManager:
    def __init__(self, cfg: Settings):
        self.cfg = cfg
        self.root = cfg.applications_abs

    # -- paths ---------------------------------------------------------------
    def folder(self, session: Session) -> Path:
        return self.root / session.folder

    def converted_dir(self, session: Session) -> Path:
        return self.folder(session) / CONVERTED_DIR

    def thumbs_dir(self, session: Session) -> Path:
        return self.folder(session) / THUMBS_DIR

    def path_of(self, session: Session, name: str) -> Path:
        p = self.folder(session) / safe_name(name)
        if not p.is_file():
            raise FileNotFoundError(f"{name} is not in {session.folder}")
        return p

    def _input(self, session: Session, index: int) -> InputFile:
        inputs = session.files.inputs
        if index < 0 or index >= len(inputs):
            raise FileError(f"No input with index {index}")
        return inputs[index]

    @staticmethod
    def _live_source(session: Session, item: InputFile) -> InputFile | None:
        if not item.source_id:
            return None
        for candidate in session.files.inputs:
            if candidate.id == item.source_id and candidate.id != item.id:
                return candidate
        return None

    # -- inputs ---------------------------------------------------------------
    def add_input_bytes(self, session: Session, original_name: str, data: bytes) -> InputFile:
        folder = self.folder(session)
        idx = len(session.files.inputs)
        original = Path(original_name).name or "file"
        name = self._unique(folder, input_file_name(idx, original))
        (folder / name).write_bytes(data)
        return self._register(session, idx, name, original)

    def add_input_path(
        self,
        session: Session,
        src: Path,
        original_name: str | None = None,
        *,
        doc_type: str | None = None,
        use_guessed_doc_type: bool = True,
        source_id: str | None = None,
        converted_format: str | None = None,
    ) -> InputFile:
        """Copy an existing file into the folder as the next input."""
        folder = self.folder(session)
        idx = len(session.files.inputs)
        original = original_name or src.name
        name = self._unique(folder, input_file_name(idx, original))
        shutil.copy2(src, folder / name)
        return self._register(
            session,
            idx,
            name,
            original,
            doc_type=doc_type,
            use_guessed_doc_type=use_guessed_doc_type,
            source_id=source_id,
            converted_format=converted_format,
        )

    def adopt(self, session: Session, name: str) -> InputFile:
        """Turn a file the user dropped into the folder into a tracked input (renamed in place)."""
        folder = self.folder(session)
        src = folder / safe_name(name)
        if not src.is_file() or name not in self.untracked(session):
            raise FileError(f"{name} is not an untracked file in this folder")
        idx = len(session.files.inputs)
        target = self._unique(folder, input_file_name(idx, name))
        src.rename(folder / target)
        return self._register(session, idx, target, name)

    def _register(
        self,
        session: Session,
        idx: int,
        name: str,
        original: str,
        *,
        doc_type: str | None = None,
        use_guessed_doc_type: bool = True,
        source_id: str | None = None,
        converted_format: str | None = None,
    ) -> InputFile:
        p = self.folder(session) / name
        resolved_doc_type = guess_doc_type(original) if use_guessed_doc_type and doc_type is None else doc_type
        item = InputFile(
            id=uuid4().hex[:8],
            index=idx,
            file=name,
            original=original,
            doc_type=resolved_doc_type,
            size=p.stat().st_size,
            pages=cv.page_count(p),
            source_id=source_id,
            converted_format=converted_format,
        )
        session.files.inputs.append(item)
        log.info("%s: input %d %s (%d bytes, %s pages)", session.folder, idx, name, item.size, item.pages)
        return item

    def set_doc_type(self, session: Session, index: int, doc_type: str | None) -> None:
        if doc_type is not None and doc_type not in DOC_TYPES:
            raise FileError(f"doc_type must be one of {DOC_TYPES}")
        self._input(session, index).doc_type = doc_type

    def remove_input(self, session: Session, index: int) -> None:
        item = self._input(session, index)
        discard(self.folder(session) / item.file)  # Recycle Bin: the user can undo it
        order = [i for i in range(len(session.files.inputs)) if i != index]
        self._apply_order(session, order)

    def remove_inputs(self, session: Session, indices: list[int] | None) -> int:
        """Move selected (or all, when indices is None) inputs to the Recycle Bin; keep finals and combined PDF."""
        if indices is None:
            return self.remove_all_inputs(session)
        unique_idx = sorted(set(indices))
        if not unique_idx:
            return 0
        for idx in unique_idx:
            self._input(session, idx)
        folder = self.folder(session)
        to_remove = set(unique_idx)
        for idx in unique_idx:
            discard(folder / session.files.inputs[idx].file)
        order = [i for i in range(len(session.files.inputs)) if i not in to_remove]
        self._apply_order(session, order)
        log.info("%s: removed %d input(s): %s", session.folder, len(unique_idx), unique_idx)
        return len(unique_idx)

    def remove_all_inputs(self, session: Session) -> int:
        """Move every tracked input file to the Recycle Bin; keep finals and combined PDF."""
        count = len(session.files.inputs)
        if not count:
            return 0
        folder = self.folder(session)
        for item in session.files.inputs:
            discard(folder / item.file)
        self._apply_order(session, [])
        log.info("%s: removed all %d input(s)", session.folder, count)
        return count

    def remove_all_files(self, session: Session) -> int:
        """Move every tracked input, final file, and combined PDF to the Recycle Bin."""
        folder = self.folder(session)
        count = 0
        for item in session.files.inputs:
            discard(folder / item.file)
            count += 1
        for final in session.files.finals:
            discard(folder / final.file)
            count += 1
        if session.files.combined:
            discard(folder / session.files.combined.file)
            count += 1
        session.files.inputs = []
        session.files.finals = []
        session.files.combined = None
        self._prune_cache(session)
        if count:
            log.info("%s: removed all %d tracked file(s)", session.folder, count)
        return count

    def reorder(self, session: Session, order: list[int]) -> None:
        n = len(session.files.inputs)
        if sorted(order) != list(range(n)):
            raise FileError(f"order must be a permutation of 0..{n - 1}")
        self._apply_order(session, order)

    def _apply_order(self, session: Session, order: list[int]) -> None:
        """``order[new_index] = old_index``. Renames files on disk, remaps finals/combined."""
        folder = self.folder(session)
        cdir = self.converted_dir(session)
        old = session.files.inputs
        remap = {old_i: new_i for new_i, old_i in enumerate(order)}
        # Two-phase rename to avoid clobbering (e.g. swapping 0 and 1).
        tmp_names: dict[int, Path] = {}
        tmp_cache: dict[int, Path] = {}
        for old_i in order:
            src = folder / old[old_i].file
            tmp = folder / f".__reorder_{old_i}_{old[old_i].file}"
            if src.exists():
                src.rename(tmp)
                tmp_names[old_i] = tmp
            cached = cdir / f"{Path(old[old_i].file).stem}.pdf"
            if cached.exists():
                ctmp = cdir / f".__reorder_{old_i}_{cached.name}"
                cached.rename(ctmp)
                tmp_cache[old_i] = ctmp
        new_inputs: list[InputFile] = []
        for new_i, old_i in enumerate(order):
            item = old[old_i]
            name = input_file_name(new_i, item.original)
            if old_i in tmp_names:
                tmp_names[old_i].rename(folder / name)
            if old_i in tmp_cache:
                tmp_cache[old_i].replace(cdir / f"{Path(name).stem}.pdf")
            new_inputs.append(item.model_copy(update={"index": new_i, "file": name}))
        # Promote orphaned derived files back to standalone once their source is removed.
        live_ids = {item.id for item in new_inputs}
        for idx, item in enumerate(new_inputs):
            if item.source_id is not None and item.source_id not in live_ids:
                new_inputs[idx] = item.model_copy(update={"source_id": None, "converted_format": None})
        session.files.inputs = new_inputs
        for f in session.files.finals:
            f.from_index = remap.get(f.from_index) if f.from_index is not None else None
        if session.files.combined:
            session.files.combined.from_indices = [remap[i] for i in session.files.combined.from_indices if i in remap]
        self._prune_cache(session)

    # -- conversions ------------------------------------------------------------
    def convert_input(self, session: Session, index: int, target: str) -> list[InputFile]:
        """Convert one input into ``target``.

        - Strictly blocked on derived files while their source input still exists (prevents cycles).
        - One conversion per (source, format): re-converting overwrites existing output(s) in place.
        - First conversion of a format is inserted right after the source (and any contiguous sibling
          conversions of the same source) so merge order stays intact.
        """
        target = target.lower().lstrip(".")
        item = self._input(session, index)
        source = self._live_source(session, item)
        if source is not None:
            raise FileError(f"{item.file} was converted from {source.file}; convert {source.file} instead.")
        folder = self.folder(session)
        src = folder / item.file
        with_tmp = self.converted_dir(session) / "standalone"
        if with_tmp.exists():
            shutil.rmtree(with_tmp, ignore_errors=True)
        try:
            outs = cv.convert(src, target, with_tmp, self.cfg.files)
            stem = Path(item.original).stem
            specs: list[tuple[Path, str]] = []
            for out in outs:
                suffix = out.name[len(src.stem):] if out.name.startswith(src.stem) else out.suffix
                specs.append((out, f"{stem}{suffix}"))

            existing_indices = [
                idx for idx, inp in enumerate(session.files.inputs)
                if inp.source_id == item.id and inp.converted_format == target
            ]
            result_ids: list[str] = []
            if existing_indices:
                shared = min(len(existing_indices), len(specs))
                cdir = self.converted_dir(session)
                for k in range(shared):
                    slot = session.files.inputs[existing_indices[k]]
                    out_path, orig_name = specs[k]
                    dest = folder / slot.file
                    shutil.copyfile(out_path, dest)
                    self._delete_file(cdir / f"{dest.stem}.pdf")
                    slot.original = orig_name
                    slot.size = dest.stat().st_size
                    slot.pages = cv.page_count(dest)
                    slot.added_at = utc_now()
                    if slot.doc_type is None and item.doc_type is not None:
                        slot.doc_type = item.doc_type
                    result_ids.append(slot.id)
                if len(specs) > shared:
                    anchor_idx = existing_indices[-1]
                    old_len = len(session.files.inputs)
                    for out_path, orig_name in specs[shared:]:
                        new = self.add_input_path(
                            session,
                            out_path,
                            orig_name,
                            doc_type=item.doc_type,
                            use_guessed_doc_type=False,
                            source_id=item.id,
                            converted_format=target,
                        )
                        result_ids.append(new.id)
                    insert_at = anchor_idx + 1
                    if insert_at < old_len:
                        new_range = list(range(old_len, len(session.files.inputs)))
                        order = list(range(insert_at)) + new_range + list(range(insert_at, old_len))
                        self._apply_order(session, order)
                elif len(existing_indices) > shared:
                    surplus = set(existing_indices[shared:])
                    for idx in sorted(surplus):
                        discard(folder / session.files.inputs[idx].file)
                    order = [i for i in range(len(session.files.inputs)) if i not in surplus]
                    self._apply_order(session, order)
            else:
                old_len = len(session.files.inputs)
                insert_at = index + 1
                while insert_at < old_len and session.files.inputs[insert_at].source_id == item.id:
                    insert_at += 1
                for out_path, orig_name in specs:
                    new = self.add_input_path(
                        session,
                        out_path,
                        orig_name,
                        doc_type=item.doc_type,
                        use_guessed_doc_type=False,
                        source_id=item.id,
                        converted_format=target,
                    )
                    result_ids.append(new.id)
                if insert_at < old_len:
                    new_range = list(range(old_len, len(session.files.inputs)))
                    order = list(range(insert_at)) + new_range + list(range(insert_at, old_len))
                    self._apply_order(session, order)

            by_id = {inp.id: inp for inp in session.files.inputs}
            return [by_id[rid] for rid in result_ids if rid in by_id]
        finally:
            shutil.rmtree(with_tmp, ignore_errors=True)

    def convert_all_to_pdf(self, session: Session) -> list[InputFile]:
        """Convert every unconverted original non-PDF input to PDF, inserted right after its source.

        Already-PDF inputs, derived inputs whose source still exists, and originals that already
        have a converted PDF are skipped. Raises FileError when nothing is eligible.
        """
        existing_pdf_sources = {
            inp.source_id
            for inp in session.files.inputs
            if inp.source_id and inp.converted_format == cv.PDF_EXT
        }
        target_ids = [
            inp.id
            for inp in session.files.inputs
            if cv.ext_of(inp.file) != cv.PDF_EXT
            and self._live_source(session, inp) is None
            and inp.id not in existing_pdf_sources
        ]
        if not target_ids:
            raise FileError("No non-PDF inputs to convert")
        added: list[InputFile] = []
        for tid in target_ids:
            current_idx = next((inp.index for inp in session.files.inputs if inp.id == tid), None)
            if current_idx is not None:
                added.extend(self.convert_input(session, current_idx, "pdf"))
        log.info("%s: convert-all-pdf %d source(s) -> %d file(s)", session.folder, len(target_ids), len(added))
        return added

    # -- finals -------------------------------------------------------------------
    def make_final(self, session: Session, index: int, x: str) -> FinalFile:
        item = self._input(session, index)
        if not item.doc_type:
            raise FileError(f"Set a document type for {item.file} first")
        folder = self.folder(session)
        src = folder / item.file
        if not src.exists():
            raise FileNotFoundError(f"{item.file} is missing on disk")
        # Replace an earlier final made from the same input.
        for old in [f for f in session.files.finals if f.from_index == index]:
            self._delete_file(folder / old.file)
            session.files.finals.remove(old)
        name = final_file_name(self.cfg.candidate_name, item.doc_type, x, cv.ext_of(src))
        taken = {f.file.lower() for f in session.files.finals}
        name = self._unique(folder, name, taken)
        shutil.copy2(src, folder / name)
        final = FinalFile(file=name, doc_type=item.doc_type, from_index=index)
        session.files.finals.append(final)
        log.info("%s: final %s from input %d", session.folder, name, index)
        return final

    # -- combine -------------------------------------------------------------------
    def combine(self, session: Session, indices: list[int] | None, x: str) -> CombinedFile:
        inputs = session.files.inputs
        if indices is None:
            indices = list(range(len(inputs)))
        if not indices:
            raise FileError("No inputs to combine")
        folder = self.folder(session)
        pdfs = [cv.to_pdf(folder / self._input(session, i).file, self.converted_dir(session), self.cfg.files) for i in indices]
        name = combined_file_name(self.cfg.candidate_name, x)
        if session.files.combined and session.files.combined.file != name:
            self._delete_file(folder / session.files.combined.file)
        out = merge_pdfs(pdfs, folder / name)
        combined = CombinedFile(file=name, from_indices=list(indices), pages=cv.page_count(out), at=utc_now())
        session.files.combined = combined
        log.info("%s: combined %s from %s (%s pages)", session.folder, name, indices, combined.pages)
        return combined

    # -- outputs -------------------------------------------------------------------
    def delete_output(self, session: Session, name: str) -> None:
        name = safe_name(name)
        folder = self.folder(session)
        if session.files.combined and session.files.combined.file == name:
            session.files.combined = None
        else:
            match = [f for f in session.files.finals if f.file == name]
            if not match:
                raise FileError(f"{name} is not a final or combined file")
            session.files.finals.remove(match[0])
        discard(folder / name)  # Recycle Bin: the user can undo it

    # -- listing / previews --------------------------------------------------------
    def untracked(self, session: Session) -> list[str]:
        folder = self.folder(session)
        known = {i.file for i in session.files.inputs} | {f.file for f in session.files.finals} | RESERVED
        if session.files.combined:
            known.add(session.files.combined.file)
        out = []
        for p in sorted(folder.iterdir()):
            if p.is_file() and p.name not in known and not p.name.startswith(".") and not p.name.endswith(".tmp"):
                out.append(p.name)
        return out

    def missing(self, session: Session) -> list[str]:
        folder = self.folder(session)
        names = [i.file for i in session.files.inputs] + [f.file for f in session.files.finals]
        if session.files.combined:
            names.append(session.files.combined.file)
        return [n for n in names if not (folder / n).exists()]

    def thumbnail(self, session: Session, name: str, width: int = 240) -> Path:
        src = self.path_of(session, name)
        tdir = self.thumbs_dir(session)
        key = f"{src.stem}.{src.stat().st_mtime_ns}.w{width}.png"
        dst = tdir / key
        if dst.exists():
            return dst
        tdir.mkdir(exist_ok=True)
        for stale in tdir.glob(f"{src.stem}.*.w{width}.png"):
            stale.unlink(missing_ok=True)
        return cv.thumbnail(src, dst, width, self.cfg.files, work_dir=self.converted_dir(session))

    # -- helpers ---------------------------------------------------------------------
    @staticmethod
    def _unique(folder: Path, name: str, taken: set[str] = frozenset()) -> str:
        if not (folder / name).exists() and name.lower() not in taken:
            return name
        stem, dot, ext = name.rpartition(".")
        if not dot:
            stem, ext = name, ""
        n = 2
        while True:
            cand = f"{stem}-{n}" + (f".{ext}" if ext else "")
            if not (folder / cand).exists() and cand.lower() not in taken:
                return cand
            n += 1

    @staticmethod
    def _delete_file(p: Path) -> None:
        try:
            p.unlink()
        except FileNotFoundError:
            pass

    def _prune_cache(self, session: Session) -> None:
        cdir = self.converted_dir(session)
        if not cdir.exists():
            return
        stems = {Path(i.file).stem for i in session.files.inputs}
        for p in cdir.glob("*.pdf"):
            if p.stem not in stems:
                p.unlink(missing_ok=True)


def reveal_in_file_manager(path: Path) -> None:
    """Open the folder holding ``path`` in Explorer (Finder, or the desktop's
    file manager elsewhere) with the file selected where the OS allows it.
    ``HTP_NO_REVEAL`` (set by the sandbox) only logs, so tests open no windows."""
    if os.environ.get("HTP_NO_REVEAL"):
        log.info("reveal skipped (HTP_NO_REVEAL): %s", path)
        return
    if sys.platform == "win32":
        # One string: explorer wants /select,"<path>" and Windows paths cannot hold quotes.
        subprocess.Popen(f'explorer /select,"{path.resolve()}"')
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path.parent)])


def open_folder_in_file_manager(folder: Path) -> None:
    """Open ``folder`` directly in Explorer (Finder, or the desktop's file manager)
    without highlighting any specific file. Honors ``HTP_NO_REVEAL``."""
    if os.environ.get("HTP_NO_REVEAL"):
        log.info("open folder skipped (HTP_NO_REVEAL): %s", folder)
        return
    resolved = folder.resolve()
    if sys.platform == "win32":
        os.startfile(str(resolved))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(resolved)])
    else:
        subprocess.Popen(["xdg-open", str(resolved)])


def x_for(session: Session, row: dict | None) -> str:
    """{X} token from Excel's row when readable, else from the engine's last written values."""
    src = row or session.review.values
    created = date.fromisoformat(session.created_at[:10])
    return x_token(
        _s(src.get("Requisition_ID")),
        _s(src.get("Organization")),
        _s(src.get("Position_Title")),
        created,
    )


def _s(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None