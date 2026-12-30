-- Starting tables for an empty database, before migrations 001 and later.
-- Matches server4_dev before migration 001 and is never applied to an existing database. No users, messages or privileges are copied.
CREATE TABLE public.users (
    username varchar(200),
    password text,
    id varchar(50) PRIMARY KEY,
    permission_level varchar(50),
    security_mode varchar(50)
);

CREATE TABLE public.messages (
    sender varchar(200),
    receiver varchar(200),
    message text,
    timestamp timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    message_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    encrypted boolean DEFAULT false,
    version integer DEFAULT 1
);
