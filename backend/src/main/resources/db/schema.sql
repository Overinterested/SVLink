CREATE TABLE IF NOT EXISTS tasks (
    id VARCHAR(36) PRIMARY KEY,
    task_type VARCHAR(50) NOT NULL,
    status VARCHAR(50) NOT NULL,
    input_files TEXT,
    parameters TEXT,
    result_file_path VARCHAR(500),
    progress_percent INT DEFAULT 0,
    error_message TEXT,
    created_at TIMESTAMP NOT NULL,
    started_at TIMESTAMP,
    completed_at TIMESTAMP,
    updated_at TIMESTAMP
    ,result_file_name VARCHAR(255)
);

CREATE TABLE IF NOT EXISTS files (
    id VARCHAR(36) PRIMARY KEY,
    task_id VARCHAR(36),
    file_name VARCHAR(255),
    file_type VARCHAR(50),
    file_size BIGINT,
    file_path VARCHAR(500),
    uploaded_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS merged_sv_sources (
    id VARCHAR(36) PRIMARY KEY,
    merge_task_id VARCHAR(36),
    merged_sv_id VARCHAR(255),
    sample_id VARCHAR(255),
    source_sv_id VARCHAR(255),
    chrom VARCHAR(50),
    start_pos BIGINT,
    end_pos BIGINT,
    sv_type VARCHAR(50),
    overlap_percentage FLOAT,
    created_at TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_created ON tasks(created_at);
CREATE INDEX IF NOT EXISTS idx_files_task ON files(task_id);
