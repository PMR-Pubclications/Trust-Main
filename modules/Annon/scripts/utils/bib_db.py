import sqlite3
from pathlib import Path

DB_PATH = Path("data/bibliography.db")

def init_bib_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS verified_sources (
        source_id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id TEXT NOT NULL,
        subject_tag TEXT NOT NULL,
        author_last TEXT NOT NULL,
        author_first TEXT NOT NULL,
        title TEXT NOT NULL,
        publisher TEXT NOT NULL,
        publication_date TEXT NOT NULL,      -- e.g., '2024-05-14' or '2024'
        isbn TEXT NOT NULL,                  -- ISBN-10 or ISBN-13 (validated)
        page_number TEXT NOT NULL,           -- e.g., '142' or '142-143'
        paragraph_number INTEGER NOT NULL,   -- Exact paragraph index on that page (1-based)
        paragraph_text TEXT NOT NULL,        -- Exact verified paragraph text from that page
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(project_id, isbn, page_number, paragraph_number)
    );
    """)

    cur.execute("""
    CREATE INDEX IF NOT EXISTS idx_subject_tag
    ON verified_sources(project_id, subject_tag);
    """)

    conn.commit()
    conn.close()
