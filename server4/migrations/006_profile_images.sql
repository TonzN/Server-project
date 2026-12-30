BEGIN;
INSERT INTO server4_migrations(version) VALUES (6);
CREATE TABLE profile_images (
    account varchar(50) PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    revision bigint NOT NULL DEFAULT 1,
    image text CHECK (image IS NULL OR
        (octet_length(image) = 12288 AND image !~ '[^A-Za-z0-9+/]'))
);
COMMIT;
