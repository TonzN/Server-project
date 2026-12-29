-- Run as schema owner after both social migrations on server4_dev.
GRANT SELECT, INSERT, UPDATE, DELETE ON friendships, memberships TO server4_app;
GRANT SELECT, INSERT, DELETE ON invitations TO server4_app;
-- Space administration uses SELECT FOR UPDATE to serialize membership changes.
GRANT SELECT, INSERT, UPDATE ON spaces TO server4_app;
GRANT SELECT, INSERT ON channels, posts TO server4_app;
GRANT SELECT ON history_cutoff TO server4_app;
GRANT SELECT, INSERT, UPDATE ON read_positions TO server4_app;
