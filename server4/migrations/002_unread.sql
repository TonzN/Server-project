BEGIN;
INSERT INTO server4_migrations (version) VALUES (2);
CREATE TABLE read_positions (
    lookup bytea PRIMARY KEY,
    sealed bytea NOT NULL
);
-- Shared cutoffs only. No account or conversation identifiers.
CREATE TABLE history_cutoff AS
SELECT COALESCE((SELECT max(message_id) FROM messages), 0) AS public_id,
       COALESCE((SELECT max(id) FROM posts), 0) AS private_id;
CREATE INDEX global_unread ON messages(message_id) WHERE receiver='global';
COMMIT;
