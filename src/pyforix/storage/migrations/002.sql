BEGIN IMMEDIATE;
CREATE TABLE tests(node_id TEXT NOT NULL, attempt INTEGER NOT NULL, phase TEXT NOT NULL, outcome TEXT NOT NULL,
start_seq INTEGER, end_seq INTEGER, duration_ns INTEGER NOT NULL, exception_type TEXT,
PRIMARY KEY(node_id,attempt,phase));
CREATE TABLE findings(id INTEGER PRIMARY KEY,seq INTEGER REFERENCES events(seq),kind TEXT NOT NULL,name TEXT NOT NULL,result TEXT NOT NULL);
CREATE TABLE memory_samples(seq INTEGER PRIMARY KEY REFERENCES events(seq),rss_bytes INTEGER,python_current_bytes INTEGER,python_peak_bytes INTEGER);
INSERT INTO schema_meta VALUES(2,datetime('now'));
COMMIT;
