-- Fix check_match_limit_before_insert Function
--
-- This updates the database function to remove reference to the deleted
-- auto_discovery_matches_this_week column and use the unified match tracking fields.
--
-- Run this SQL directly in your database (Render dashboard SQL console or psql)

-- Drop old function
DROP FUNCTION IF EXISTS check_match_limit_before_insert(UUID, NUMERIC);

-- Create updated function (from schema.py lines 671-706)
CREATE OR REPLACE FUNCTION check_match_limit_before_insert(
    p_campaign_id UUID,
    p_vetting_score NUMERIC
) RETURNS BOOLEAN AS $$
DECLARE
    v_person_id INTEGER;
    v_plan_type TEXT;
    v_current_matches INTEGER;
    v_weekly_limit INTEGER;
BEGIN
    -- Only check for quality matches
    IF p_vetting_score < 50 THEN
        RETURN TRUE; -- Allow low-score matches
    END IF;

    -- Get user details
    SELECT c.person_id, cp.plan_type, cp.current_weekly_matches, cp.weekly_match_allowance
    INTO v_person_id, v_plan_type, v_current_matches, v_weekly_limit
    FROM campaigns c
    JOIN client_profiles cp ON c.person_id = cp.person_id
    WHERE c.campaign_id = p_campaign_id;

    -- No profile = admin/unlimited
    IF NOT FOUND THEN
        RETURN TRUE;
    END IF;

    -- Check limits
    IF v_weekly_limit IS NOT NULL AND v_current_matches >= v_weekly_limit THEN
        RAISE NOTICE 'User % has reached weekly limit of % matches', v_person_id, v_weekly_limit;
        RETURN FALSE;
    END IF;

    RETURN TRUE;
END;
$$ LANGUAGE plpgsql;

-- Verify the function was created correctly
SELECT
    proname as function_name,
    pg_get_functiondef(oid) as definition
FROM pg_proc
WHERE proname = 'check_match_limit_before_insert';
