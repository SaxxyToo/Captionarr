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

JOBS = (
    (
        """CREATE TABLE job (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            request_key TEXT NOT NULL,
            item INTEGER NOT NULL REFERENCES item (id),
            recording INTEGER NOT NULL REFERENCES recording (id),
            action TEXT NOT NULL,
            desired_revision TEXT NOT NULL,
            fence INTEGER NOT NULL,
            state TEXT NOT NULL CHECK (state IN
                ('queued', 'claimed', 'paused', 'done', 'cancelled', 'superseded', 'failed')),
            attempt INTEGER NOT NULL DEFAULT 0,
            worker TEXT,
            claimed REAL,
            lease_until REAL,
            created REAL NOT NULL,
            updated REAL NOT NULL,
            evidence TEXT,
            UNIQUE (item, recording, action, fence)
        ) STRICT""",
        "CREATE INDEX job_request_key ON job (request_key, id)",
        "CREATE INDEX job_queue ON job (state, created)",
        """CREATE TABLE job_lane (
            item INTEGER NOT NULL REFERENCES item (id),
            recording INTEGER NOT NULL REFERENCES recording (id),
            action TEXT NOT NULL,
            fence INTEGER NOT NULL,
            active_job INTEGER REFERENCES job (id),
            desired_revision TEXT,
            PRIMARY KEY (item, recording, action)
        ) STRICT""",
        """CREATE TABLE job_event (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job INTEGER NOT NULL REFERENCES job (id),
            at REAL NOT NULL,
            kind TEXT NOT NULL,
            worker TEXT,
            fence INTEGER,
            detail TEXT
        ) STRICT""",
        """CREATE TABLE publication (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job INTEGER NOT NULL REFERENCES job (id),
            item INTEGER NOT NULL REFERENCES item (id),
            recording INTEGER NOT NULL REFERENCES recording (id),
            destination TEXT NOT NULL,
            attempt INTEGER NOT NULL,
            generation INTEGER NOT NULL,
            worker TEXT NOT NULL,
            requested REAL NOT NULL,
            UNIQUE (destination, generation)
        ) STRICT""",
    ),
    tuple(f"DROP TABLE {t}" for t in ("publication", "job_event", "job_lane", "job")),
)

DELIVERY = (
    (
        """CREATE TABLE delivery (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            publication INTEGER NOT NULL UNIQUE REFERENCES publication (id),
            destination TEXT NOT NULL,
            state TEXT NOT NULL CHECK (state IN
                ('pending', 'staged', 'swapped', 'verified', 'abandoned', 'failed', 'unresolved')),
            prior_digest TEXT,
            intended_digest TEXT NOT NULL,
            installed_digest TEXT,
            marker TEXT,
            created REAL NOT NULL,
            updated REAL NOT NULL
        ) STRICT""",
        "CREATE INDEX delivery_destination ON delivery (destination)",
        "CREATE INDEX delivery_state ON delivery (state)",
    ),
    ("DROP TABLE delivery",),
)

# Only a verified delivery can authorize reuse. A digest can serve multiple generations.
EXPORTS = (
    ("CREATE TABLE export_copy (digest TEXT PRIMARY KEY, data BLOB NOT NULL) STRICT",),
    ("DROP TABLE export_copy",),
)

# What was heard in one piece of a run, kept at once, so that a stopped run goes on at the next piece. No words is an
# answer too. Bounds are samples, and ``sound`` is the digest of exactly what the recogniser was given.
PIECES = (
    (
        """CREATE TABLE piece (
            run INTEGER NOT NULL REFERENCES run (id), n INTEGER NOT NULL, first INTEGER NOT NULL, last INTEGER NOT NULL,
            sound TEXT NOT NULL, words TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY (run, n)
        ) STRICT""",
        *_fixed("piece", "run = NEW.run AND n = NEW.n"),
    ),
    ("DROP TABLE piece",),
)

# How a doubtful place was settled. ``question`` is everything the chooser was shown, with the heard text and all the
# candidates; ``text`` is what these words are to be read as, which is the heard text unless the result is "replaced".
DECISIONS = (
    (
        """CREATE TABLE decision (
            id INTEGER PRIMARY KEY, transcript INTEGER NOT NULL REFERENCES transcript (id),
            first INTEGER NOT NULL, last INTEGER NOT NULL, question TEXT NOT NULL, chooser TEXT,
            result TEXT NOT NULL CHECK (result IN ('replaced', 'kept', 'refused', 'unavailable', 'no_chooser')),
            text TEXT NOT NULL, why TEXT NOT NULL, created REAL NOT NULL
        ) STRICT""",
        "CREATE INDEX decision_transcript ON decision (transcript, first)",
        *_fixed("decision", "id = NEW.id"),
    ),
    ("DROP TABLE decision",),
)

VIDEOS = (
    (
        "ALTER TABLE delivery ADD COLUMN source_ref INTEGER",
        "ALTER TABLE delivery ADD COLUMN source_path BLOB",
        "ALTER TABLE delivery ADD COLUMN source_blocks BLOB",
    ),
    (
        "ALTER TABLE delivery DROP COLUMN source_blocks",
        "ALTER TABLE delivery DROP COLUMN source_path",
        "ALTER TABLE delivery DROP COLUMN source_ref",
    ),
)

# How sure the recogniser was of each passage of a piece. NULL means that it did not say, as in every older row.
SIGNALS = (("ALTER TABLE piece ADD COLUMN signals TEXT",), ("ALTER TABLE piece DROP COLUMN signals",))

# The limits at which the recogniser gave up on an answer for this piece. NULL means that it did not say.
LIMITS = (("ALTER TABLE piece ADD COLUMN limits TEXT",), ("ALTER TABLE piece DROP COLUMN limits",))

# How long each word of the piece is quiet at its beginning, in seconds. NULL means that nobody measured it.
SILENCE = (("ALTER TABLE piece ADD COLUMN silence TEXT",), ("ALTER TABLE piece DROP COLUMN silence",))

# Personal spellings, as a history: the newest row of a name or term in a scope counts, and one without text takes the
# choice back. They are private and never part of a glossary release.
SPELLINGS = (
    (
        """CREATE TABLE spelling_choice (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, term TEXT,
            franchise TEXT, series TEXT, season INTEGER, community_slug TEXT, text TEXT, created REAL NOT NULL,
            CHECK ((name IS NULL) <> (term IS NULL)),
            CHECK (coalesce(franchise, series, community_slug) IS NOT NULL)
        ) STRICT""",
        *_fixed("spelling_choice", "id = NEW.id"),
    ),
    ("DROP TABLE spelling_choice",),
)

# The signs and lyrics that were read from a translated track of a source, as JSON, and how many lines were not taken.
SIGN_SETS = (
    (
        """CREATE TABLE sign_set (
            id INTEGER PRIMARY KEY AUTOINCREMENT, source INTEGER NOT NULL REFERENCES source (id),
            stream INTEGER NOT NULL, lines TEXT NOT NULL, not_taken TEXT NOT NULL, created REAL NOT NULL,
            UNIQUE (source, stream, lines, not_taken)
        ) STRICT""",
        *_fixed("sign_set", "id = NEW.id"),
    ),
    ("DROP TABLE sign_set",),
)

# The folders of the operator, their videos as they were last seen, and which show an item belongs to. ``file`` holds
# what can be found out again; what a person answered is in ``wanted``, as a history: the newest row counts.
LIBRARY = (
    (
        """CREATE TABLE root (
            id INTEGER PRIMARY KEY AUTOINCREMENT, path BLOB NOT NULL UNIQUE,
            kind TEXT NOT NULL CHECK (kind IN ('anime', 'mixed')), created REAL NOT NULL
        ) STRICT""",
        """CREATE TABLE show (
            id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, year INTEGER, created REAL NOT NULL
        ) STRICT""",
        """CREATE TABLE show_id (
            provider TEXT NOT NULL, value TEXT NOT NULL, show INTEGER NOT NULL REFERENCES show (id),
            PRIMARY KEY (provider, value), UNIQUE (show, provider)
        ) STRICT""",
        "ALTER TABLE item ADD COLUMN show INTEGER REFERENCES show (id)",
        "CREATE UNIQUE INDEX item_show ON item (show, coalesce(season, -1), episode) WHERE show IS NOT NULL",
        """CREATE TABLE wanted (
            id INTEGER PRIMARY KEY AUTOINCREMENT, show INTEGER REFERENCES show (id), item INTEGER REFERENCES item (id),
            answer TEXT NOT NULL CHECK (answer IN ('belongs', 'on', 'off', 'open')), given_by TEXT NOT NULL,
            created REAL NOT NULL, CHECK ((show IS NULL) <> (item IS NULL))
        ) STRICT""",
        *_fixed("wanted", "id = NEW.id"),
        """CREATE TABLE file (
            path BLOB PRIMARY KEY, root INTEGER NOT NULL REFERENCES root (id), size INTEGER NOT NULL,
            changed INTEGER NOT NULL, beside TEXT NOT NULL, since REAL NOT NULL, unclear TEXT,
            show INTEGER REFERENCES show (id), season INTEGER, episode TEXT, kind TEXT,
            item INTEGER REFERENCES item (id), state TEXT, reason TEXT
        ) STRICT""",
    ),
    (
        "DROP TABLE file", "DROP TABLE wanted", "DROP INDEX item_show", "ALTER TABLE item DROP COLUMN show",
        "DROP TABLE show_id", "DROP TABLE show", "DROP TABLE root",
    ),
)  # fmt: skip

MIGRATIONS = (
    IDENTITIES, WORDS, JOBS, DELIVERY, EXPORTS, PIECES, DECISIONS, VIDEOS, SIGNALS, LIMITS, SPELLINGS, SILENCE,
    SIGN_SETS, LIBRARY,
)  # fmt: skip
