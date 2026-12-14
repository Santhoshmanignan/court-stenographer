CREATE SCHEMA IF NOT EXISTS desk;
REVOKE ALL ON SCHEMA desk FROM PUBLIC;
CREATE TABLE IF NOT EXISTS desk.sessions (
 token text PRIMARY KEY, owner uuid NOT NULL, email text NOT NULL,
 touched timestamptz DEFAULT now(), created timestamptz DEFAULT now()
);
CREATE TABLE IF NOT EXISTS desk.files (
 owner uuid NOT NULL, path text NOT NULL, content bytea NOT NULL,
 PRIMARY KEY(owner,path)
);
CREATE TABLE IF NOT EXISTS desk.usage (
 account text NOT NULL, day date DEFAULT current_date, calls integer NOT NULL,
 PRIMARY KEY(account,day)
);
