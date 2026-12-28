-- FC-P09 compatibility guard.
-- DO NOT APPLY A SECOND FEEDBACK CENTRE NOTIFICATION TABLE.
-- The supported platform audience migration is:
--   notifications_v2/sql/027_notifications_v2_platform_audience_preflight_read_only.sql
--   notifications_v2/sql/028_notifications_v2_platform_audience_apply.sql
DO $fc_p09_superseded$
BEGIN
  RAISE EXCEPTION 'FC_P09_SUPERSEDED_USE_NOTIFICATIONS_V2_027_028';
END
$fc_p09_superseded$;
