BEGIN;
INSERT INTO server4_migrations(version) VALUES (7);
CREATE TABLE voice_channels (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    space integer NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    name varchar(64) NOT NULL,
    UNIQUE(space, name)
);
COMMIT;
