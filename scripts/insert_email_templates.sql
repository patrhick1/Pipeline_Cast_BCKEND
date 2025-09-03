-- Email Templates for Free Users (Mail Merge) - Version 3 SIMPLIFIED
-- Only 4 essential templates to avoid overwhelming users

-- Clear existing email templates first
DELETE FROM pitch_templates WHERE template_type = 'email_template';

-- Template 1: Standard Introduction (Most Common)
INSERT INTO pitch_templates (
    template_id,
    media_type,
    template_type,
    target_media_type,
    language_code,
    tone,
    prompt_body,
    created_by
) VALUES (
    'email_template_standard',
    'email',
    'email_template',
    'podcast',
    'en',
    'professional_friendly',
    'Hi {host_name},

I recently listened to your episode "{episode_title}" on {podcast_name} and really enjoyed it.

{client_bio}

I can discuss:
{campaign_angles}

Would you be interested in having me as a guest on {podcast_name}?

Best,
{client_name}',
    'system'
);

-- Template 2: Quick Pitch (For Busy Hosts)
INSERT INTO pitch_templates (
    template_id,
    media_type,
    template_type,
    target_media_type,
    language_code,
    tone,
    prompt_body,
    created_by
) VALUES (
    'email_template_quick',
    'email',
    'email_template',
    'podcast',
    'en',
    'concise',
    'Hi {host_name},

I would be perfect for {podcast_name}.

{client_bio_short}

Topics I cover:
{campaign_angles}

Interested?

{client_name}',
    'system'
);

-- Template 3: Category/Topic Match (Show Relevance)
INSERT INTO pitch_templates (
    template_id,
    media_type,
    template_type,
    target_media_type,
    language_code,
    tone,
    prompt_body,
    created_by
) VALUES (
    'email_template_topic_match',
    'email',
    'email_template',
    'podcast',
    'en',
    'professional',
    'Hi {host_name},

As a {podcast_category} podcast, {podcast_name} is the perfect platform for my expertise.

{client_bio}

I specialize in: {campaign_keywords_formatted}

I can provide your audience with insights on:
{campaign_angles}

Let''s discuss how I can add value to your show.

Thanks,
{client_name}',
    'system'
);

-- Template 4: Follow-up (For Second Outreach)
INSERT INTO pitch_templates (
    template_id,
    media_type,
    template_type,
    target_media_type,
    language_code,
    tone,
    prompt_body,
    created_by
) VALUES (
    'email_template_followup',
    'email',
    'email_template',
    'podcast',
    'en',
    'friendly',
    'Hi {host_name},

Following up on my previous email about being a guest on {podcast_name}.

Quick reminder: {client_bio_short}

I can discuss:
{campaign_angles}

Would love to know if you''re interested!

{client_name}',
    'system'
);

-- Create template placeholder mappings table
CREATE TABLE IF NOT EXISTS template_placeholder_mappings (
    placeholder_name VARCHAR(100) PRIMARY KEY,
    source_table VARCHAR(100),
    source_column VARCHAR(100),
    transformation TEXT,
    example_value TEXT
);

-- Document only the placeholders we actually use
INSERT INTO template_placeholder_mappings (placeholder_name, source_table, source_column, transformation, example_value) 
VALUES
('host_name', 'media', 'host_names[1]', 'First element of host_names array', 'John'),
('podcast_name', 'media', 'name', 'Direct', 'The Joe Rogan Experience'),
('podcast_category', 'media', 'category', 'Direct', 'Business'),
('episode_title', 'episodes', 'title', 'Most recent episode', 'How to Start a Business'),
('client_name', 'campaigns', 'campaign_name', 'Direct', 'Dr. Jane Smith'),
('client_bio', 'campaigns', 'campaign_bio', 'Full bio', 'Dr. Jane Smith is a renowned expert...'),
('client_bio_short', 'campaigns', 'campaign_bio', 'First 150 characters', 'Dr. Jane Smith is a renowned expert in...'),
('campaign_angles', 'campaigns', 'campaign_angles', 'Direct', '• Topic 1\n• Topic 2\n• Topic 3'),
('campaign_keywords_formatted', 'campaigns', 'campaign_keywords', 'Array to comma-separated', 'AI, Technology, Innovation')
ON CONFLICT (placeholder_name) DO UPDATE 
SET source_table = EXCLUDED.source_table,
    source_column = EXCLUDED.source_column,
    transformation = EXCLUDED.transformation,
    example_value = EXCLUDED.example_value;

-- Template metadata for UI display
CREATE TABLE IF NOT EXISTS template_metadata (
    template_id VARCHAR(100) PRIMARY KEY,
    display_name VARCHAR(100),
    description TEXT,
    use_case TEXT,
    preview_image_url TEXT,
    sort_order INTEGER
);

INSERT INTO template_metadata (template_id, display_name, description, use_case, sort_order)
VALUES
('email_template_standard', 'Standard Introduction', 'A friendly, professional introduction referencing a recent episode', 'Best for first-time outreach when you''ve listened to their show', 1),
('email_template_quick', 'Quick Pitch', 'Short and to the point - perfect for busy podcast hosts', 'Use when you want to grab attention quickly', 2),
('email_template_topic_match', 'Topic Match', 'Emphasizes how your expertise matches their podcast focus', 'Great when your expertise strongly aligns with their show theme', 3),
('email_template_followup', 'Follow-up', 'A friendly reminder for hosts who haven''t responded', 'Use 7-14 days after your initial pitch', 4)
ON CONFLICT (template_id) DO UPDATE
SET display_name = EXCLUDED.display_name,
    description = EXCLUDED.description,
    use_case = EXCLUDED.use_case,
    sort_order = EXCLUDED.sort_order;