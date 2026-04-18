"""
db.py — Database initialization and helpers
"""
import hashlib
import hmac
import os
import secrets
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data.db')


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = MEMORY")   # works on all filesystems
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac(
        'sha256', password.encode('utf-8'), salt.encode('utf-8'), 100_000
    )
    return f"{salt}${h.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, h = stored.split('$', 1)
    except ValueError:
        return False
    check = hashlib.pbkdf2_hmac(
        'sha256', password.encode('utf-8'), salt.encode('utf-8'), 100_000
    )
    return hmac.compare_digest(h, check.hex())


def init_db():
    """
    Create tables if they don't exist.
    On first run (no users), create a bootstrap invite and return its code.
    """
    conn = get_db()
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS users (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            username      TEXT    UNIQUE NOT NULL COLLATE NOCASE,
            password_hash TEXT    NOT NULL,
            invited_by    INTEGER REFERENCES users(id),
            created_at    TEXT    DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS sessions (
            token      TEXT    PRIMARY KEY,
            user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at TEXT    DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS invites (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            code        TEXT    UNIQUE NOT NULL,
            created_by  INTEGER REFERENCES users(id),   -- NULL = bootstrap
            used_by     INTEGER REFERENCES users(id),
            used_at     TEXT,
            created_at  TEXT    DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS phone_numbers (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            number     TEXT    UNIQUE NOT NULL,
            name       TEXT,
            added_by   INTEGER NOT NULL REFERENCES users(id),
            created_at TEXT    DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS reviews (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            phone_id   INTEGER NOT NULL REFERENCES phone_numbers(id) ON DELETE CASCADE,
            user_id    INTEGER NOT NULL REFERENCES users(id),
            rating     INTEGER NOT NULL CHECK(rating >= 1 AND rating <= 5),
            text       TEXT,
            created_at TEXT    DEFAULT (datetime('now'))
        );
    ''')
    conn.commit()

    count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    bootstrap_code = None
    if count == 0:
        bootstrap_code = secrets.token_urlsafe(12)
        conn.execute(
            "INSERT INTO invites (code, created_by) VALUES (?, NULL)",
            (bootstrap_code,)
        )
        conn.commit()

    conn.close()
    return bootstrap_code
