-- Run as schema owner after migrations 001 through 009 on server4_dev.
GRANT SELECT, INSERT ON signal_devices TO server4_app;
GRANT UPDATE (sealed) ON posts TO server4_app;
GRANT SELECT, INSERT ON voice_channels TO server4_app;
GRANT SELECT, INSERT, UPDATE ON profile_images TO server4_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON friendships, memberships TO server4_app;
GRANT SELECT, INSERT, DELETE ON invitations TO server4_app;
-- Space administration uses SELECT FOR UPDATE to serialize membership changes.
GRANT SELECT, INSERT, UPDATE ON spaces TO server4_app;
GRANT SELECT, INSERT ON channels, posts TO server4_app;
GRANT UPDATE (name) ON channels TO server4_app;
GRANT SELECT ON history_cutoff TO server4_app;
GRANT SELECT, INSERT, UPDATE ON read_positions TO server4_app;
GRANT UPDATE (body, edited, deleted) ON posts TO server4_app;
GRANT UPDATE (message, edited, deleted) ON messages TO server4_app;
GRANT INSERT ON deletion_audit TO server4_app;
GRANT SELECT, INSERT, DELETE ON account_bans TO server4_app;
GRANT INSERT ON operator_audit TO server4_app;
GRANT UPDATE (permission_level) ON users TO server4_app;
