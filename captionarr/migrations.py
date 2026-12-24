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

MIGRATIONS = (IDENTITIES,)
