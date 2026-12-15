"""Index read-back-confirmed KlippingSA publications for source-window deduplication."""
import math
import sqlite3


class PublishedHistory:
    def __init__(self, path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS published_history (
                    media_sha256 TEXT PRIMARY KEY, source_id TEXT NOT NULL,
                    source_start REAL NOT NULL, source_end REAL NOT NULL,
                    video_id TEXT NOT NULL UNIQUE, public_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS published_source_window
                ON published_history (source_id, source_start, source_end);
            ''')

    def connect(self):
        from contextlib import closing

        return closing(sqlite3.connect(self.path, timeout=5))

    def overlapping_video(self, source_id, start, end):
        self._validate_window(source_id, start, end)
        with self.connect() as db:
            row = db.execute('''SELECT video_id FROM published_history
            WHERE source_id = ? AND source_start < ? AND source_end > ?
            ORDER BY public_at DESC LIMIT 1''', (source_id, end, start)).fetchone()
        return row[0] if row else None

    def record_public(self, receipt, *, source_id, start, end):
        if receipt.get('status') != 'VERIFIED_PUBLIC':
            raise ValueError('Published history requires public readback')
        self._validate_window(source_id, start, end)
        with self.connect() as db, db:
            db.execute('''INSERT INTO published_history
                (media_sha256, source_id, source_start, source_end, video_id, public_at)
                VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(media_sha256) DO NOTHING''',
                (receipt['media_sha256'], source_id, start, end, receipt['video_id'], receipt['public_at']))

    @staticmethod
    def _validate_window(source_id, start, end):
        if not source_id or not math.isfinite(start + end) or not 0 <= start < end:
            raise ValueError('Invalid published source window')
