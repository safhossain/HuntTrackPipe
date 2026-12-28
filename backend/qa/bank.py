"""Curated, PII-redacted Q&A bank (``JobHunting/qa_bank.json``) and custom PII terms
(``JobHunting/pii_terms.json``). Kept separate from per-application ``session.json``
so submitted application records stay intact while bank entries stay canonical and safe.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from threading import Lock
from uuid import uuid4

from pydantic import BaseModel, Field

from ..filelock import process_lock
from ..sessions.models import utc_now

BANK_SCHEMA_VERSION = 1
_LOCK_TIMEOUT_S = 15.0
_BANK_LOCK = Lock()


class QABankEntry(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:8])
    question: str
    answer: str
    voice_sample: bool = False
    tags: list[str] = Field(default_factory=list)
    source_folder: str | None = None
    source_question_id: str | None = None
    updated_at: str = Field(default_factory=utc_now)


class QABankFile(BaseModel):
    schema_version: int = BANK_SCHEMA_VERSION
    entries: list[QABankEntry] = Field(default_factory=list)


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class QABankStore:
    def __init__(self, path: Path):
        self.path = path
        self._lock_file = path.with_suffix(".lock")

    def _load_unlocked(self) -> QABankFile:
        if not self.path.exists():
            return QABankFile()
        raw = self.path.read_text(encoding="utf-8-sig").strip()
        if not raw:
            return QABankFile()
        return QABankFile.model_validate_json(raw)

    def _save_unlocked(self, bank: QABankFile) -> None:
        _atomic_write(self.path, bank.model_dump_json(indent=2) + "\n")

    def list_entries(self) -> list[QABankEntry]:
        return self._load_unlocked().entries

    def get(self, entry_id: str) -> QABankEntry | None:
        for entry in self.list_entries():
            if entry.id == entry_id:
                return entry
        return None

    def find_by_source(self, folder: str, question_id: str) -> QABankEntry | None:
        for entry in self.list_entries():
            if entry.source_folder == folder and entry.source_question_id == question_id:
                return entry
        return None

    def add_or_update(
        self,
        *,
        question: str,
        answer: str,
        voice_sample: bool = False,
        tags: list[str] | None = None,
        source_folder: str | None = None,
        source_question_id: str | None = None,
        entry_id: str | None = None,
    ) -> QABankEntry:
        q_clean = " ".join(question.split())
        a_clean = answer.strip()
        if not q_clean or not a_clean:
            raise ValueError("Both question and answer are required for the Q&A bank.")
        with _BANK_LOCK:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with process_lock(self._lock_file, _LOCK_TIMEOUT_S):
                bank = self._load_unlocked()
                existing: QABankEntry | None = None
                if entry_id:
                    existing = next((e for e in bank.entries if e.id == entry_id), None)
                elif source_folder and source_question_id:
                    existing = next(
                        (e for e in bank.entries if e.source_folder == source_folder and e.source_question_id == source_question_id),
                        None,
                    )
                clean_tags = [t.strip() for t in (tags or []) if t.strip()]
                now = utc_now()
                if existing is not None:
                    existing.question = q_clean
                    existing.answer = a_clean
                    existing.voice_sample = voice_sample
                    if tags is not None:
                        existing.tags = clean_tags
                    existing.updated_at = now
                    saved = existing
                else:
                    saved = QABankEntry(
                        question=q_clean,
                        answer=a_clean,
                        voice_sample=voice_sample,
                        tags=clean_tags or (["voice"] if voice_sample else ["factual"]),
                        source_folder=source_folder,
                        source_question_id=source_question_id,
                        updated_at=now,
                    )
                    bank.entries.append(saved)
                self._save_unlocked(bank)
                return saved

    def update(
        self,
        entry_id: str,
        *,
        question: str | None = None,
        answer: str | None = None,
        voice_sample: bool | None = None,
        tags: list[str] | None = None,
    ) -> QABankEntry:
        with _BANK_LOCK:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with process_lock(self._lock_file, _LOCK_TIMEOUT_S):
                bank = self._load_unlocked()
                target = next((e for e in bank.entries if e.id == entry_id), None)
                if target is None:
                    raise FileNotFoundError(f"No Q&A bank entry {entry_id!r}")
                if question is not None:
                    q_clean = " ".join(question.split())
                    if not q_clean:
                        raise ValueError("Question text cannot be empty.")
                    target.question = q_clean
                if answer is not None:
                    a_clean = answer.strip()
                    if not a_clean:
                        raise ValueError("Answer text cannot be empty.")
                    target.answer = a_clean
                if voice_sample is not None:
                    target.voice_sample = voice_sample
                if tags is not None:
                    target.tags = [t.strip() for t in tags if t.strip()]
                target.updated_at = utc_now()
                self._save_unlocked(bank)
                return target

    def delete(self, entry_id: str) -> None:
        with _BANK_LOCK:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with process_lock(self._lock_file, _LOCK_TIMEOUT_S):
                bank = self._load_unlocked()
                before = len(bank.entries)
                bank.entries = [e for e in bank.entries if e.id != entry_id]
                if len(bank.entries) == before:
                    raise FileNotFoundError(f"No Q&A bank entry {entry_id!r}")
                self._save_unlocked(bank)


class PIITermsStore:
    """User-managed list of custom sensitive terms (``JobHunting/pii_terms.json``)."""

    def __init__(self, path: Path):
        self.path = path
        self._lock_file = path.with_suffix(".lock")

    def list_terms(self) -> list[str]:
        if not self.path.exists():
            return []
        raw = self.path.read_text(encoding="utf-8-sig").strip()
        if not raw:
            return []
        data = json.loads(raw)
        terms = data.get("terms") if isinstance(data, dict) else data
        if not isinstance(terms, list):
            return []
        return [str(t).strip() for t in terms if str(t).strip()]

    def set_terms(self, terms: list[str]) -> list[str]:
        seen: set[str] = set()
        cleaned: list[str] = []
        for t in terms:
            val = str(t).strip()
            if val and val.casefold() not in seen:
                seen.add(val.casefold())
                cleaned.append(val)
        with _BANK_LOCK:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with process_lock(self._lock_file, _LOCK_TIMEOUT_S):
                _atomic_write(self.path, json.dumps({"terms": cleaned}, indent=2, ensure_ascii=False) + "\n")
        return cleaned
