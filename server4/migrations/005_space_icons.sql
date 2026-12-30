-- Apply as schema owner, then refresh tools/social_grants.sql.
BEGIN;
INSERT INTO server4_migrations(version) VALUES (5);
ALTER TABLE spaces
    -- Older snapshots select spaces.* and must remain JSON serializable.
    ADD COLUMN icon text,
    ADD COLUMN icon_version bigint NOT NULL DEFAULT 0,
    ADD CONSTRAINT server_icon_size CHECK (
        icon IS NULL OR (kind = 'server' AND octet_length(icon) = 12288
                         AND icon !~ '[^A-Za-z0-9+/]')
    );
COMMIT;
