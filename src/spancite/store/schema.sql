PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS spans (
 trace_id TEXT, span_id TEXT, parent_span_id TEXT, service TEXT, service_version TEXT,
 name TEXT, kind INTEGER, start_ns INTEGER, end_ns INTEGER, status_code INTEGER,
 status_message TEXT, attrs TEXT, events TEXT, PRIMARY KEY(trace_id,span_id)
) STRICT;
CREATE INDEX IF NOT EXISTS spans_time ON spans(start_ns,service,status_code);
CREATE TABLE IF NOT EXISTS logs (
 log_id TEXT PRIMARY KEY, ts_ns INTEGER, severity INTEGER, service TEXT, body TEXT,
 trace_id TEXT, span_id TEXT, attrs TEXT
) STRICT;
CREATE INDEX IF NOT EXISTS logs_time ON logs(ts_ns,service,severity);
CREATE VIRTUAL TABLE IF NOT EXISTS logs_fts USING fts5(body,content=logs,content_rowid=rowid,tokenize='trigram');
CREATE TRIGGER IF NOT EXISTS logs_ai AFTER INSERT ON logs BEGIN
 INSERT INTO logs_fts(rowid,body) VALUES (new.rowid,new.body); END;
CREATE TRIGGER IF NOT EXISTS logs_ad AFTER DELETE ON logs BEGIN
 INSERT INTO logs_fts(logs_fts,rowid,body) VALUES ('delete',old.rowid,old.body); END;
CREATE TABLE IF NOT EXISTS deploys (
 deploy_id TEXT PRIMARY KEY, service TEXT, version TEXT, first_seen_ns INTEGER, source TEXT
) STRICT;
CREATE TABLE IF NOT EXISTS incidents (
 incident_id TEXT PRIMARY KEY,title TEXT,window_start_ns INTEGER,window_end_ns INTEGER,
 hint TEXT,created_at_ns INTEGER
) STRICT;
CREATE TABLE IF NOT EXISTS investigations (
 investigation_id TEXT PRIMARY KEY,incident_id TEXT,status TEXT,provider TEXT,model TEXT,
 prompt_hash TEXT,budget TEXT,usage TEXT,report TEXT,verification TEXT,started_ns INTEGER,finished_ns INTEGER
) STRICT;
CREATE TABLE IF NOT EXISTS steps (
 investigation_id TEXT,step_no INTEGER,kind TEXT,name TEXT,request TEXT,response TEXT,
 tokens_in INTEGER,tokens_out INTEGER,latency_ms INTEGER,
 PRIMARY KEY(investigation_id,step_no,name)
) STRICT;
CREATE TABLE IF NOT EXISTS evidence (
 investigation_id TEXT,ref TEXT,kind TEXT,first_step INTEGER,
 PRIMARY KEY(investigation_id,ref)
) STRICT;
