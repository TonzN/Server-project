BEGIN;
INSERT INTO server4_migrations(version) VALUES (9);
-- Existing IDs stay unchanged. Duplicate usernames abort and roll back this migration.
ALTER TABLE users ALTER COLUMN id SET DEFAULT gen_random_uuid()::text;
CREATE UNIQUE INDEX users_username ON users(username);
COMMIT;
