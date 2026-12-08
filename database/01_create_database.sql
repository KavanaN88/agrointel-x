-- STEP 1 (pgAdmin): connect to the "postgres" database as the postgres user, open Query Tool, run this file.
-- Creates the application user and the database. If you already have them, errors saying "already exists" are harmless.
CREATE ROLE agriagent LOGIN PASSWORD 'agriagent';
CREATE DATABASE agriagent OWNER agriagent;
-- Next: in pgAdmin right-click Databases > Refresh, open the new "agriagent" database, open Query Tool, run 02_schema_complete.sql.
