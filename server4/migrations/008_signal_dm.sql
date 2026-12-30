BEGIN;
INSERT INTO server4_migrations(version) VALUES (8);
CREATE TABLE signal_devices (
    account varchar(50) PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    bundle text NOT NULL CHECK (octet_length(bundle) BETWEEN 1 AND 4096)
);
ALTER TABLE posts ADD COLUMN sealed text
    CHECK (sealed IS NULL OR (peer IS NOT NULL AND body='' AND NOT deleted
                              AND octet_length(sealed) BETWEEN 3 AND 44000));
COMMIT;
