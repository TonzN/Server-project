BEGIN;
INSERT INTO server4_migrations(version) VALUES (3);
ALTER TABLE messages ADD COLUMN edited boolean NOT NULL DEFAULT false,
                     ADD COLUMN deleted boolean NOT NULL DEFAULT false;
ALTER TABLE posts ADD COLUMN edited boolean NOT NULL DEFAULT false,
                  ADD COLUMN deleted boolean NOT NULL DEFAULT false;
CREATE TABLE deletion_audit (
    occurred timestamptz NOT NULL DEFAULT now(),
    sealed bytea NOT NULL
);
COMMIT;
