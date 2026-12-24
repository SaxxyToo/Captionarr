"""Numbered changes to the database, each as ``(up, down)``. Never edit one that was released; add the next."""

IDENTITIES = (
    (
        """CREATE TABLE item (
            id INTEGER PRIMARY KEY AUTOINCREMENT, work TEXT, season INTEGER, episode TEXT, created REAL NOT NULL
        ) STRICT""",
        """CREATE TABLE external_id (
            provider TEXT NOT NULL, value TEXT NOT NULL, item INTEGER NOT NULL REFERENCES item (id),
            PRIMARY KEY (provider, value), UNIQUE (item, provider)
        ) STRICT""",
        """CREATE TABLE cut (
            id INTEGER PRIMARY KEY AUTOINCREMENT, item INTEGER NOT NULL REFERENCES item (id),
            fingerprint TEXT NOT NULL, marks TEXT NOT NULL, created REAL NOT NULL
        ) STRICT""",
        "CREATE INDEX cut_fingerprint ON cut (fingerprint)",
        """CREATE TABLE source (
            id INTEGER PRIMARY KEY AUTOINCREMENT, cut INTEGER NOT NULL REFERENCES cut (id), created REAL NOT NULL
        ) STRICT""",
        "CREATE INDEX source_cut ON source (cut)",
        """CREATE TABLE recording (
            id INTEGER PRIMARY KEY AUTOINCREMENT, item INTEGER NOT NULL REFERENCES item (id),
            fingerprint TEXT NOT NULL, channels INTEGER NOT NULL, created REAL NOT NULL, UNIQUE (item, fingerprint)
        ) STRICT""",
        """CREATE TABLE track (
            source INTEGER NOT NULL REFERENCES source (id), position INTEGER NOT NULL,
            recording INTEGER NOT NULL REFERENCES recording (id), language TEXT,
            offset REAL NOT NULL, marks TEXT NOT NULL,
            PRIMARY KEY (source, position)
        ) STRICT""",
        "CREATE INDEX track_recording ON track (recording)",
        """CREATE TABLE sighting (
            id INTEGER PRIMARY KEY AUTOINCREMENT, path BLOB NOT NULL, source INTEGER NOT NULL REFERENCES source (id),
            since REAL NOT NULL, until REAL
        ) STRICT""",
        "CREATE UNIQUE INDEX sighting_now ON sighting (path) WHERE until IS NULL",
        """CREATE TABLE verdict (
            id INTEGER PRIMARY KEY AUTOINCREMENT, a INTEGER NOT NULL REFERENCES recording (id),
            b INTEGER NOT NULL REFERENCES recording (id),
            answer TEXT NOT NULL CHECK (answer IN ('same', 'other', 'unknown')),
            given_by TEXT NOT NULL, evidence TEXT, created REAL NOT NULL, CHECK (a < b)
        ) STRICT""",
        """CREATE TABLE choice (
            id INTEGER PRIMARY KEY AUTOINCREMENT, item INTEGER NOT NULL REFERENCES item (id),
            recording INTEGER NOT NULL REFERENCES recording (id), given_by TEXT NOT NULL, created REAL NOT NULL
        ) STRICT""",
    ),
    tuple(
        f"DROP TABLE {t}"
        for t in ("choice", "verdict", "sighting", "track", "recording", "source", "cut", "external_id", "item")
    ),
)


def _fixed(table: str, key: str) -> tuple[str, ...]:
    """Triggers that keep every row of a table as it was written. ``INSERT OR REPLACE`` needs one of its own."""
    refuse = f"BEGIN SELECT RAISE(ABORT, '{table} never changes'); END"
    known = f"WHEN EXISTS (SELECT 1 FROM {table} WHERE {key})"
    return (
        f"CREATE TRIGGER {table}_no_update BEFORE UPDATE ON {table} {refuse}",
        f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} {refuse}",
        f"CREATE TRIGGER {table}_no_replace BEFORE INSERT ON {table} {known} {refuse}",
    )


# A run is written before the call and a transcript after it, so a run without a transcript never finished.
WORDS = (
    (
        """CREATE TABLE run (
            id INTEGER PRIMARY KEY AUTOINCREMENT, source INTEGER NOT NULL, position INTEGER NOT NULL,
            offset REAL NOT NULL, request TEXT NOT NULL, identity TEXT, created REAL NOT NULL,
            FOREIGN KEY (source, position) REFERENCES track (source, position)
        ) STRICT""",
        "CREATE INDEX run_identity ON run (identity)",
        """CREATE TABLE transcript (
            id INTEGER PRIMARY KEY AUTOINCREMENT, run INTEGER NOT NULL UNIQUE REFERENCES run (id),
            chunks INTEGER, words INTEGER NOT NULL, created REAL NOT NULL
        ) STRICT""",
        """CREATE TABLE chunk (
            transcript INTEGER NOT NULL REFERENCES transcript (id), n INTEGER NOT NULL,
            start REAL NOT NULL, "end" REAL NOT NULL, PRIMARY KEY (transcript, n)
        ) STRICT""",
        """CREATE TABLE word (
            transcript INTEGER NOT NULL REFERENCES transcript (id), n INTEGER NOT NULL, text TEXT NOT NULL,
            start REAL, "end" REAL, confidence REAL, chunk INTEGER, PRIMARY KEY (transcript, n),
            FOREIGN KEY (transcript, chunk) REFERENCES chunk (transcript, n)
        ) STRICT""",
        *_fixed("run", "id = NEW.id"),
        *_fixed("transcript", "id = NEW.id OR run = NEW.run"),
        *_fixed("chunk", "transcript = NEW.transcript AND n = NEW.n"),
        *_fixed("word", "transcript = NEW.transcript AND n = NEW.n"),
        """CREATE TRIGGER chunk_no_more BEFORE INSERT ON chunk
            WHEN NEW.n NOT BETWEEN 0 AND (SELECT coalesce(chunks, 0) FROM transcript WHERE id = NEW.transcript) - 1
            BEGIN SELECT RAISE(ABORT, 'chunk never changes'); END""",
        """CREATE TRIGGER word_no_more BEFORE INSERT ON word
            WHEN NEW.n NOT BETWEEN 0 AND (SELECT words FROM transcript WHERE id = NEW.transcript) - 1
            BEGIN SELECT RAISE(ABORT, 'word never changes'); END""",
    ),
    tuple(f"DROP TABLE {t}" for t in ("word", "chunk", "transcript", "run")),
)

MIGRATIONS = (IDENTITIES, WORDS)
