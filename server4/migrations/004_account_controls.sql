BEGIN;
INSERT INTO server4_migrations(version) VALUES (4);
CREATE TABLE account_bans (
    lookup bytea PRIMARY KEY
);
CREATE TABLE operator_audit (
    occurred timestamptz NOT NULL DEFAULT now(),
    sealed bytea NOT NULL
);
COMMIT;
