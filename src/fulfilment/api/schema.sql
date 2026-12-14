-- SQLite mirror for private offline replay. Open read-only in the API.
PRAGMA foreign_keys=ON;
CREATE TABLE runs (
    run_id TEXT PRIMARY KEY, source TEXT NOT NULL, feature_hash TEXT NOT NULL,
    capacity INTEGER NOT NULL CHECK(capacity=100), reentry TEXT NOT NULL CHECK(reentry='daily')
) WITHOUT ROWID;
CREATE TABLE mornings (
    run_id TEXT REFERENCES runs, cutoff TEXT, eligible INTEGER NOT NULL CHECK(eligible>=0),
    PRIMARY KEY(run_id, cutoff)
) WITHOUT ROWID;
CREATE TABLE candidates (
    run_id TEXT, cutoff TEXT, order_id TEXT, deadline TEXT NOT NULL CHECK(deadline>cutoff),
    age_hours REAL NOT NULL CHECK(age_hours>=0), remaining_hours REAL NOT NULL CHECK(remaining_hours>0),
    approved_at TEXT CHECK(approved_at<=cutoff), handoff_at TEXT CHECK(handoff_at<=cutoff),
    milestone TEXT NOT NULL, ambiguous INTEGER NOT NULL CHECK(ambiguous IN (0,1)),
    seller_count INTEGER NOT NULL CHECK(seller_count>=0), seller_id TEXT,
    seller_n INTEGER NOT NULL CHECK(seller_n>=0), seller_rate REAL NOT NULL CHECK(seller_rate BETWEEN 0 AND 1),
    market_rate REAL NOT NULL CHECK(market_rate BETWEEN 0 AND 1), action TEXT NOT NULL,
    PRIMARY KEY(run_id, cutoff, order_id), FOREIGN KEY(run_id,cutoff) REFERENCES mornings
) WITHOUT ROWID;
CREATE INDEX seller_lookup ON candidates(run_id,cutoff,seller_id);
CREATE TABLE rankings (
    run_id TEXT, cutoff TEXT, strategy TEXT CHECK(strategy IN ('deadline','milestone')),
    rank INTEGER CHECK(rank>0), order_id TEXT NOT NULL, score INTEGER NOT NULL, reason TEXT NOT NULL,
    PRIMARY KEY(run_id,cutoff,strategy,rank), UNIQUE(run_id,cutoff,strategy,order_id),
    FOREIGN KEY(run_id,cutoff,order_id) REFERENCES candidates
) WITHOUT ROWID;
