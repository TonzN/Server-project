-- Apply as schema owner, never as the runtime role.
BEGIN;
CREATE TABLE IF NOT EXISTS server4_migrations (
    version integer PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO server4_migrations (version) VALUES (1);

CREATE TABLE friendships (
    sender varchar(50) REFERENCES users(id) NOT NULL,
    recipient varchar(50) REFERENCES users(id) NOT NULL,
    accepted boolean NOT NULL DEFAULT false,
    CHECK (sender <> recipient)
);
CREATE UNIQUE INDEX friendship_pair ON friendships
    (least(sender, recipient), greatest(sender, recipient));
CREATE INDEX friendship_recipient ON friendships(recipient);
CREATE INDEX friendship_sender ON friendships(sender);

CREATE TABLE spaces (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name varchar(64) NOT NULL,
    kind text NOT NULL CHECK (kind IN ('group','server'))
);
CREATE TABLE memberships (
    space integer REFERENCES spaces(id) ON DELETE CASCADE,
    account varchar(50) REFERENCES users(id),
    role text NOT NULL CHECK (role IN ('owner','admin','member')),
    PRIMARY KEY(space, account)
);
CREATE UNIQUE INDEX space_owner ON memberships(space) WHERE role='owner';
CREATE INDEX account_spaces ON memberships(account);
CREATE TABLE invitations (
    space integer REFERENCES spaces(id) ON DELETE CASCADE,
    account varchar(50) REFERENCES users(id),
    inviter varchar(50) NOT NULL REFERENCES users(id),
    PRIMARY KEY(space, account)
);
CREATE INDEX account_invites ON invitations(account);
CREATE TABLE channels (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    space integer NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    name varchar(64) NOT NULL,
    UNIQUE(space, name)
);
CREATE TABLE posts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    channel integer REFERENCES channels(id) ON DELETE CASCADE,
    peer varchar(50) REFERENCES users(id),
    author varchar(50) NOT NULL REFERENCES users(id),
    body varchar(4000) NOT NULL,
    sent timestamptz NOT NULL DEFAULT now(),
    CHECK ((channel IS NULL) <> (peer IS NULL))
);
CREATE INDEX channel_posts ON posts(channel, id);
CREATE INDEX direct_posts ON posts(author, peer, id);
COMMIT;
