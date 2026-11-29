-- Runs once, on first start of an empty data volume.
-- The main "jobs" database is created by POSTGRES_DB; tests get their own.
CREATE DATABASE jobs_test OWNER jobs;
