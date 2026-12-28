BEGIN IMMEDIATE;
CREATE TABLE schema_meta(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
INSERT INTO schema_meta VALUES(1,datetime('now'));
CREATE TABLE sessions(
 singleton INTEGER PRIMARY KEY CHECK(singleton=1), id TEXT NOT NULL UNIQUE,
 created_at TEXT NOT NULL, ended_at TEXT, status TEXT NOT NULL
 CHECK(status IN ('recording','completed','failed','interrupted','limited')),
 target_display TEXT NOT NULL, python_version TEXT NOT NULL, recorder_version TEXT NOT NULL,
 mode TEXT NOT NULL, config_json TEXT NOT NULL, exit_code INTEGER, outcome TEXT, reason TEXT,
 last_committed_seq INTEGER NOT NULL DEFAULT 0, dropped_events INTEGER NOT NULL DEFAULT 0,
 queue_peak INTEGER NOT NULL DEFAULT 0, partial_count INTEGER NOT NULL DEFAULT 0,
 truncated_count INTEGER NOT NULL DEFAULT 0,
 gap_count INTEGER NOT NULL DEFAULT 0, backpressure_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE sources(
 id INTEGER PRIMARY KEY, relative_path TEXT NOT NULL, content_hash TEXT NOT NULL,
 content_text TEXT, capture_status TEXT NOT NULL, UNIQUE(relative_path,content_hash)
);
CREATE TABLE frames(
 id TEXT PRIMARY KEY, parent_id TEXT REFERENCES frames(id), source_id INTEGER NOT NULL REFERENCES sources(id),
 function_name TEXT NOT NULL, first_line INTEGER, thread_id TEXT NOT NULL,
 entered_seq INTEGER NOT NULL, exited_seq INTEGER
);
CREATE TABLE events(
 seq INTEGER PRIMARY KEY, elapsed_ns INTEGER NOT NULL, event_type TEXT NOT NULL, phase TEXT NOT NULL,
 thread_id TEXT NOT NULL, frame_id TEXT REFERENCES frames(id), source_id INTEGER REFERENCES sources(id),
 line INTEGER, previous_observed_line INTEGER, capture_status TEXT NOT NULL
);
CREATE TABLE exceptions(
 seq INTEGER PRIMARY KEY REFERENCES events(seq), type_name TEXT NOT NULL,
 traceback_json TEXT NOT NULL, disposition TEXT NOT NULL
);
CREATE TABLE checkpoints(
 seq INTEGER PRIMARY KEY REFERENCES events(seq), codec TEXT NOT NULL,
 model_version INTEGER NOT NULL, state_blob BLOB NOT NULL, complete INTEGER NOT NULL
);
CREATE TABLE state_deltas(
 seq INTEGER PRIMARY KEY REFERENCES events(seq), codec TEXT NOT NULL,
 model_version INTEGER NOT NULL, delta_blob BLOB NOT NULL, valid INTEGER NOT NULL
);
CREATE TABLE variable_changes(
 seq INTEGER NOT NULL REFERENCES events(seq), frame_id TEXT NOT NULL REFERENCES frames(id),
 variable_name TEXT NOT NULL, operation TEXT NOT NULL, type_tag TEXT, scalar_number REAL,
 value_status TEXT NOT NULL, PRIMARY KEY(seq,variable_name)
) WITHOUT ROWID;
CREATE INDEX idx_event_frame ON events(frame_id,seq);
CREATE INDEX idx_event_type ON events(event_type,seq);
CREATE INDEX idx_event_time ON events(elapsed_ns,seq);
CREATE INDEX idx_event_source ON events(source_id,line,seq);
CREATE INDEX idx_event_thread ON events(thread_id,seq);
CREATE INDEX idx_var_history ON variable_changes(frame_id,variable_name,seq);
CREATE INDEX idx_var_name ON variable_changes(variable_name,seq);
CREATE INDEX idx_checkpoint ON checkpoints(complete,seq);
COMMIT;
