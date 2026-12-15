"""Kho lịch sử chat - tầng 3 (SQLite trong thư mục cache; FTS5 nếu có, không thì LIKE).

Đây chỉ là kho dữ liệu. Keeper (team/keeper.py) là bên dùng kho này.
"""
import os
import re
import sqlite3
import threading
import time

from .config import session_dir


class Memory:
    def __init__(self, path):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()  # Maker có thể chạy công cụ song song
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS entries("
            "id INTEGER PRIMARY KEY, ts TEXT, turn TEXT, who TEXT, content TEXT)"
        )
        try:
            self.db.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS entries_fts USING fts5("
                "content, content='entries', content_rowid='id')"
            )
            self.fts = True
        except sqlite3.OperationalError:
            self.fts = False
        self.db.commit()

    def add(self, turn, who, content):
        with self._lock:
            cur = self.db.execute(
                "INSERT INTO entries(ts, turn, who, content) VALUES(?,?,?,?)",
                (time.strftime("%Y-%m-%d %H:%M:%S"), turn, who, content),
            )
            if self.fts:
                self.db.execute(
                    "INSERT INTO entries_fts(rowid, content) VALUES(?,?)",
                    (cur.lastrowid, content),
                )
            self.db.commit()

    def recent(self, n=10):
        with self._lock:
            return self.db.execute(
                "SELECT id, ts, turn, who, content FROM entries ORDER BY id DESC LIMIT ?", (n,)
            ).fetchall()

    def search(self, q, n=10):
        """Tìm theo từ khóa; nhiều từ thì khớp bất kỳ từ nào (OR)."""
        with self._lock:
            tokens = re.findall(r"\w+", q)
            if not tokens:
                return []
            if self.fts:
                try:
                    match = " OR ".join(f'"{t}"' for t in tokens)
                    return self.db.execute(
                        "SELECT e.id, e.ts, e.turn, e.who, e.content "
                        "FROM entries_fts JOIN entries e ON e.id = entries_fts.rowid "
                        "WHERE entries_fts MATCH ? ORDER BY e.id DESC LIMIT ?", (match, n)
                    ).fetchall()
                except sqlite3.OperationalError:
                    pass
            cond = " OR ".join("content LIKE ?" for _ in tokens)
            return self.db.execute(
                f"SELECT id, ts, turn, who, content FROM entries WHERE {cond} "
                "ORDER BY id DESC LIMIT ?", (*[f"%{t}%" for t in tokens], n)
            ).fetchall()


def db_path():
    return os.path.join(session_dir(), "memory.db")


def open_default():
    return Memory(db_path())


def format_rows(rows, width=300):
    if not rows:
        return "(không có kết quả)"
    out = []
    for i, ts, turn, who, content in rows:
        text = content.replace("\n", " ")
        if len(text) > width:
            text = text[:width] + "..."
        out.append(f"#{i} {ts} [{turn}] {who}: {text}")
    return "\n".join(out)
