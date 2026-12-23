"""Load prebuilt indexes and retrieve passages by skill."""
from __future__ import annotations

import heapq
import os
import sqlite3
import threading
from contextlib import closing, contextmanager
from pathlib import Path

from .attachments import AttachmentCancelled
from .config import SKILLS, valid_skill
from .paths import DATA_ROOT, resolve_model_path

TOP_K = 5
MODEL_NAME = "bge-large-zh-v1.5"
VECTOR_DIMENSIONS = 1024
PACKAGE_VERSION = 1
QUERY_PREFIX = "为这个句子生成表示以用于检索相关文章："


class QueryEncoder:
    FILES = ("config.json", "tokenizer.json", "model.safetensors")

    def __init__(self):
        path = resolve_model_path(Path("weights") / MODEL_NAME)
        if not all((path / filename).is_file() for filename in self.FILES):
            raise ValueError(f"缺少本地知识检索模型，请将配置、分词器和 safetensors 权重放到 {path}。")
        try:
            import torch
            from tokenizers import Tokenizer
            from transformers import BertModel
        except ImportError as exc:
            raise RuntimeError("缺少本地知识检索依赖，请安装 requirements.txt。") from exc
        torch.set_num_threads(min(4, os.cpu_count() or 1))
        self.torch = torch
        self.tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=512)
        self.model = BertModel.from_pretrained(path, local_files_only=True, use_safetensors=True).eval()
        if self.model.config.hidden_size != VECTOR_DIMENSIONS:
            raise ValueError("本地向量模型维度与已导入知识包不匹配。")

    def encode(self, question):
        row = self.tokenizer.encode(QUERY_PREFIX + question)
        torch = self.torch
        with torch.inference_mode():
            output = self.model(input_ids=torch.tensor([row.ids]),
                                attention_mask=torch.tensor([row.attention_mask]))
            return torch.nn.functional.normalize(output.last_hidden_state[:, 0], dim=1)[0].numpy()


class KnowledgeStore:
    def __init__(self, path=DATA_ROOT / "data" / "knowledge.sqlite3"):
        self.path = Path(path)
        self._encoder = None
        self._encoder_lock = threading.Lock()

    def search_question(self, skills, question, cancelled=lambda: False):
        if not question.strip() or cancelled() or not self.has_documents(skills):
            return []
        with self._encoder_lock:
            if cancelled():
                return []
            if self._encoder is None:
                self._encoder = QueryEncoder()
            if cancelled():
                return []
            vector = self._encoder.encode(question)
        return self.search(skills, vector, cancelled)

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY,
                    skill TEXT NOT NULL,
                    name TEXT NOT NULL,
                    digest TEXT NOT NULL,
                    warnings TEXT NOT NULL,
                    UNIQUE(skill, name, digest)
                );
                CREATE TABLE IF NOT EXISTS passages (
                    id INTEGER PRIMARY KEY,
                    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                    position INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    vector BLOB NOT NULL
                );
                CREATE INDEX IF NOT EXISTS passages_document ON passages(document_id);
            """)
            yield db

    def skills(self):
        skills = {}
        if self.path.is_file():
            with self.connect() as db:
                for (key,) in db.execute("""
                    SELECT DISTINCT d.skill FROM documents d
                    WHERE EXISTS (SELECT 1 FROM passages p WHERE p.document_id=d.id)
                    ORDER BY d.skill
                """):
                    if valid_skill(key):
                        skills[key] = SKILLS.get(key, key)
        return skills

    def documents(self, skill):
        with self.connect() as db:
            return db.execute("""
                SELECT d.id, d.name, COUNT(p.id), d.warnings
                FROM documents d JOIN passages p ON p.document_id = d.id
                WHERE d.skill = ? GROUP BY d.id ORDER BY d.name, d.id
            """, (skill,)).fetchall()

    def reference_text(self, source):
        """Resolve an older reference that only stored the source label."""
        title, _, position = source.rpartition(" · 片段 ")
        label, _, name = title.rpartition(" / ")
        if not label or not name or not position.isascii() or not position.isdecimal() or not self.path.is_file():
            return ""
        try:
            with self.connect() as db:
                rows = db.execute("""
                    SELECT d.skill, p.text FROM documents d JOIN passages p ON p.document_id=d.id
                    WHERE d.name=? AND p.position=?
                """, (name, position))
                matches = {text for skill, text in rows if SKILLS.get(skill, skill) == label}
        except sqlite3.Error:
            return ""
        return next(iter(matches)) if len(matches) == 1 else ""

    def has_documents(self, skills):
        if not self.path.is_file():
            return False
        with self.connect() as db:
            return any(db.execute("SELECT 1 FROM documents WHERE skill=? LIMIT 1", (skill,)).fetchone()
                       for skill in skills)

    @staticmethod
    def insert_document(db, skill, name, digest, warnings, rows):
        cursor = db.execute("""
            INSERT INTO documents(skill, name, digest, warnings) VALUES (?, ?, ?, ?)
            ON CONFLICT(skill, name, digest) DO NOTHING
        """, (skill, name, digest, warnings))
        if cursor.rowcount == 0:
            return False
        document_id = cursor.lastrowid
        db.executemany("INSERT INTO passages(document_id, position, text, vector) VALUES (?, ?, ?, ?)",
                       ((document_id, *row) for row in rows))
        return True

    def import_package(self, skill, path, cancelled=lambda: False):
        if skill is not None and not valid_skill(skill):
            raise ValueError("未知技能。")
        package_path = Path(path).resolve()
        if package_path == self.path.resolve():
            raise ValueError("请选择服务器导出的知识包。")
        added = duplicates = 0
        with closing(sqlite3.connect(package_path.as_uri() + "?mode=ro", uri=True)) as source:
            source.execute("PRAGMA trusted_schema = OFF")
            source.execute("BEGIN")
            if source.execute("PRAGMA user_version").fetchone()[0] != PACKAGE_VERSION:
                raise ValueError("知识包版本不匹配，请用服务器导出工具重新生成。")
            tables = source.execute("""
                SELECT name FROM sqlite_schema WHERE type = 'table'
                    AND name IN ('documents', 'passages') AND sql NOT LIKE 'CREATE VIRTUAL TABLE%'
            """).fetchall()
            if len(tables) != 2:
                raise ValueError("知识包缺少资料或片段表。")
            documents = source.execute(
                "SELECT id, skill, name, digest, warnings FROM documents WHERE ? IS NULL OR skill=?",
                (skill, skill),
            )
            with self.connect() as destination:
                for document_id, package_skill, name, digest, warnings in documents:
                    if cancelled():
                        raise AttachmentCancelled()
                    if not valid_skill(package_skill):
                        raise ValueError("知识包包含无效的技能名称。")
                    rows = source.execute("""
                        SELECT position, text, vector FROM passages WHERE document_id=? ORDER BY position
                    """, (document_id,))
                    if self.insert_document(destination, package_skill, name, digest, warnings,
                                            self.package_rows(rows, cancelled)):
                        added += 1
                    else:
                        duplicates += 1
                if cancelled():
                    raise AttachmentCancelled()
                if not added and not duplicates:
                    label = SKILLS.get(skill, skill)
                    raise ValueError(f"知识包没有 {label} 的资料。" if label else "知识包没有可导入的资料。")
        return added, duplicates

    @staticmethod
    def package_rows(rows, cancelled):
        count = 0
        for position, text, vector in rows:
            if cancelled():
                raise AttachmentCancelled()
            if (not isinstance(position, int) or position != count + 1 or not isinstance(text, str)
                    or not text.strip() or not isinstance(vector, bytes) or len(vector) != VECTOR_DIMENSIONS * 4):
                raise ValueError("知识包包含无效片段或向量。")
            count += 1
            yield position, text, vector
        if not count:
            raise ValueError("知识包中存在没有片段的资料。")

    def remove_document(self, skill, document_id):
        with self.connect() as db:
            db.execute("DELETE FROM documents WHERE skill=? AND id=?", (skill, document_id))

    def search(self, skills, vector, cancelled=lambda: False):
        skills = tuple(dict.fromkeys(skill for skill in skills if valid_skill(skill)))
        if not skills or not self.path.exists() or cancelled():
            return []
        import numpy as np
        query = np.asarray(vector, dtype=np.float32)
        if query.shape != (VECTOR_DIMENSIONS,) or not np.isfinite(query).all():
            raise ValueError("问题向量格式或维度不匹配。")
        norm = np.linalg.norm(query)
        if not np.isfinite(norm) or norm <= 0:
            raise ValueError("问题向量无效。")
        query = query / norm
        placeholders = ",".join("?" for _ in skills)
        with self.connect() as db:
            db.execute("BEGIN")
            cursor = db.execute(f"""
                SELECT p.id, p.vector FROM documents d JOIN passages p ON p.document_id = d.id
                WHERE d.skill IN ({placeholders})
            """, skills)
            batch = cursor.fetchmany(256)
            best = []
            while batch and not cancelled():
                matrix = np.frombuffer(b"".join(vector for _, vector in batch), dtype="<f4").reshape(-1, query.size)
                scores = matrix @ query
                ranked = [(float(score), -row[0]) for score, row in zip(scores, batch)]
                best = heapq.nlargest(TOP_K, best + ranked)
                batch = cursor.fetchmany(256)
            if cancelled():
                return []
            ids = [-key for _, key in best]
            return [
                dict(zip(("skill", "name", "position", "text"), db.execute("""
                    SELECT d.skill, d.name, p.position, p.text FROM passages p
                    JOIN documents d ON d.id = p.document_id WHERE p.id = ?
                """, (passage_id,)).fetchone()))
                for passage_id in ids
            ]
