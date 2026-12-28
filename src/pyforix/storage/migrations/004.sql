BEGIN IMMEDIATE;
CREATE TABLE memory_summary(
 singleton INTEGER PRIMARY KEY CHECK(singleton=1),
 snapshot_status TEXT NOT NULL, collections INTEGER NOT NULL,
 collected INTEGER NOT NULL, uncollectable INTEGER NOT NULL
);
CREATE TABLE allocation_sites(
 relative_path TEXT NOT NULL, line INTEGER NOT NULL, net_bytes INTEGER NOT NULL,
 net_blocks INTEGER NOT NULL, PRIMARY KEY(relative_path,line)
);
INSERT INTO schema_meta VALUES(4,datetime('now'));
COMMIT;
