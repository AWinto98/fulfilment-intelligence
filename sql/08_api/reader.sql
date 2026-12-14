-- Run once after migrate.sql with psql -v reader_login=fulfilment_api.
-- CREATE ROLE deliberately rejects existing logins with unknown grants.
\set ON_ERROR_STOP on
BEGIN;
CREATE ROLE :"reader_login" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT
    NOREPLICATION NOBYPASSRLS;
GRANT fulfilment_reader TO :"reader_login" WITH INHERIT FALSE, SET TRUE;
ALTER ROLE :"reader_login" SET default_transaction_read_only = on;
ALTER ROLE :"reader_login" SET statement_timeout = '3s';
COMMIT;
