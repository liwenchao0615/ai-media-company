-- Version 2: lets `mc.py import-legacy` bring in the first 一人片场 edition without mixing old samples with new ones.
ALTER TABLE productions ADD COLUMN legacy_ref TEXT;
ALTER TABLE topics ADD COLUMN legacy_ref TEXT;
CREATE UNIQUE INDEX ux_productions_legacy ON productions(legacy_ref) WHERE legacy_ref IS NOT NULL;
