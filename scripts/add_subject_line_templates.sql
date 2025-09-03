-- Add subject line templates to template_metadata table
-- This allows customizing subject lines per template without code changes

-- First, ensure the template_metadata table has a subject_template column
ALTER TABLE template_metadata 
ADD COLUMN IF NOT EXISTS subject_template TEXT,
ADD COLUMN IF NOT EXISTS subject_variations JSONB DEFAULT '[]'::jsonb;

-- Add comments for clarity
COMMENT ON COLUMN template_metadata.subject_template IS 'Primary subject line template with placeholders like {episode_title}';
COMMENT ON COLUMN template_metadata.subject_variations IS 'Array of alternative subject line templates to provide variety';

-- Update existing templates with subject line templates
-- Now using episode_theme when available for more engaging subject lines
UPDATE template_metadata SET
    subject_template = 'Great episode about {episode_theme} - {client_name} would add value',
    subject_variations = '[
        "Your {episode_theme} discussion → {client_name} has insights to share",
        "Loved your episode on {episode_title} - guest suggestion",
        "{client_name} - Expert on {episode_theme} for {podcast_name}",
        "Following your {episode_theme} episode - perfect guest match"
    ]'::jsonb
WHERE template_id = 'email_template_standard';

UPDATE template_metadata SET
    subject_template = 'Quick thought on your {episode_theme} episode',
    subject_variations = '[
        "Re: {episode_theme} - perfect guest for you",
        "Quick guest idea after your {episode_title} episode",
        "5-minute read: {episode_theme} expert for {podcast_name}",
        "{episode_keyword} expert - quick guest suggestion"
    ]'::jsonb
WHERE template_id = 'email_template_quick';

UPDATE template_metadata SET
    subject_template = 'Expert on {episode_theme} for {podcast_name}',
    subject_variations = '[
        "Following your {episode_theme} discussion - guest suggestion",
        "Your {episode_title} episode → perfect follow-up guest",
        "Building on your {episode_theme} content",
        "{client_name} - Aligns perfectly with your {episode_theme} topics"
    ]'::jsonb
WHERE template_id = 'email_template_topic_match';

UPDATE template_metadata SET
    subject_template = 'Following up - {client_name} for {podcast_name}',
    subject_variations = '[
        "Re: {client_name} as a guest on {podcast_name}",
        "Circling back on my guest proposal",
        "Quick follow-up: {client_name} for {podcast_name}"
    ]'::jsonb
WHERE template_id = 'email_template_followup';

-- Create a function to get a random subject variation
CREATE OR REPLACE FUNCTION get_random_subject_template(
    p_template_id TEXT,
    p_include_variations BOOLEAN DEFAULT TRUE
) RETURNS TEXT AS $$
DECLARE
    v_subject_template TEXT;
    v_variations JSONB;
    v_all_templates TEXT[];
    v_random_index INTEGER;
BEGIN
    -- Get the primary template and variations
    SELECT 
        subject_template,
        subject_variations
    INTO 
        v_subject_template,
        v_variations
    FROM template_metadata
    WHERE template_id = p_template_id;
    
    -- If not including variations or no variations exist, return primary
    IF NOT p_include_variations OR v_variations IS NULL OR jsonb_array_length(v_variations) = 0 THEN
        RETURN v_subject_template;
    END IF;
    
    -- Build array of all possible templates
    v_all_templates := ARRAY[v_subject_template];
    
    -- Add variations to the array
    FOR i IN 0..jsonb_array_length(v_variations) - 1 LOOP
        v_all_templates := array_append(v_all_templates, v_variations->>i);
    END LOOP;
    
    -- Pick a random template
    v_random_index := floor(random() * array_length(v_all_templates, 1)) + 1;
    
    RETURN v_all_templates[v_random_index];
END;
$$ LANGUAGE plpgsql;

-- Example usage:
-- SELECT get_random_subject_template('email_template_standard', TRUE);

-- Create a view for easy access to templates with their subjects
CREATE OR REPLACE VIEW email_templates_with_subjects AS
SELECT 
    pt.template_id,
    tm.display_name,
    tm.description,
    tm.use_case,
    pt.tone,
    tm.subject_template,
    tm.subject_variations,
    SUBSTRING(pt.prompt_body, 1, 200) || '...' as body_preview
FROM pitch_templates pt
LEFT JOIN template_metadata tm ON pt.template_id = tm.template_id
WHERE pt.template_type = 'email_template'
ORDER BY COALESCE(tm.sort_order, 999), pt.created_at DESC;

-- Grant appropriate permissions
GRANT SELECT ON email_templates_with_subjects TO PUBLIC;

COMMENT ON VIEW email_templates_with_subjects IS 'View combining email templates with their subject line templates for easy access by the mail merge service';