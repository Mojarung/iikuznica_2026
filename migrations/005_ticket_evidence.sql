ALTER TABLE tickets ADD COLUMN verified_operations jsonb NOT NULL DEFAULT '[]';
