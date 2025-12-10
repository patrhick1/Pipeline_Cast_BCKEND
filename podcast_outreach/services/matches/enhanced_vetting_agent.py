# podcast_outreach/services/matches/enhanced_vetting_agent.py
import logging
import json
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone

from pydantic import BaseModel, Field

from podcast_outreach.services.ai.gemini_client import GeminiService
from podcast_outreach.services.ai.anthropic_client import AnthropicService
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.queries import episodes as episode_queries
from podcast_outreach.services.media.quality_updater import update_media_quality_scores

logger = logging.getLogger(__name__)

# --- Pydantic Models for Structured LLM Output ---

class VettingCriterion(BaseModel):
    criterion: str = Field(description="A specific criterion for evaluating the podcast's fit.")
    reasoning: str = Field(description="Why this criterion is important based on the client's goals.")
    weight: int = Field(description="The importance of this criterion on a scale of 1 to 5.", ge=1, le=5)

class VettingChecklist(BaseModel):
    checklist: List[VettingCriterion] = Field(description="A list of vetting criteria.")

class CriterionScore(BaseModel):
    criterion: str = Field(description="The specific criterion being scored.")
    score: int = Field(description="The score from 0 to 100 for this criterion.", ge=0, le=100)
    justification: str = Field(description="The justification for the score, citing specific evidence from the podcast data.")

class VettingAnalysis(BaseModel):
    scores: List[CriterionScore] = Field(description="A list of scores for each criterion.")
    final_summary: str = Field(description="A concise final summary of the podcast's fit, explaining the overall score. MUST be between 80-110 words.")
    topic_match_analysis: str = Field(description="Specific analysis of how well the podcast topics match the client's expertise areas. Keep to 100-150 words.")

# --- Enhanced Vetting Agent Service ---

class EnhancedVettingAgent:
    """An intelligent agent to vet podcast opportunities using comprehensive questionnaire data."""

    def __init__(self, model_name: str = "gemini-2.0-flash"):
        self.model_name = model_name
        if "claude" in model_name:
            self.ai_service = AnthropicService()
        else:
            self.ai_service = GeminiService()
        logger.info(f"EnhancedVettingAgent initialized with model: {model_name}")

    def _extract_comprehensive_client_profile(self, campaign_data: Dict[str, Any]) -> Dict[str, Any]:
        """Extract all relevant information from questionnaire responses for vetting."""
        questionnaire = campaign_data.get('questionnaire_responses', {})
        if questionnaire is None:
            questionnaire = {}
        
        # Extract all relevant fields
        profile = {
            'client_name': campaign_data.get('client_name', ''),  # From people.full_name via JOIN
            'ideal_podcast_description': campaign_data.get('ideal_podcast_description', ''),
            'campaign_angles': campaign_data.get('campaign_angles', ''),  # Client's positioning/angles
            'expertise_topics': [],
            'suggested_topics': [],
            'key_messages': [],
            'audience_requirements': {},
            'media_preferences': {},
            'promotion_items': [],
            'social_proof': {},
            'content_themes': []
        }
        
        # Extract expertise topics from multiple sources
        professional_bio = questionnaire.get('professionalBio', {})
        if isinstance(professional_bio, dict):
            expertise = professional_bio.get('expertiseTopics', '')
            if expertise:
                if isinstance(expertise, list):
                    profile['expertise_topics'].extend(expertise)
                elif isinstance(expertise, str):
                    profile['expertise_topics'].extend([t.strip() for t in expertise.split(',') if t.strip()])
        
        # Extract suggested topics
        suggested_topics = questionnaire.get('suggestedTopics', {})
        if isinstance(suggested_topics, dict):
            topics = suggested_topics.get('topics', '')
            if topics:
                if isinstance(topics, list):
                    profile['suggested_topics'].extend(topics)
                elif isinstance(topics, str):
                    # Parse numbered list or comma-separated topics
                    import re
                    topic_list = re.split(r'\d+\.\s*|\n|,', topics)
                    profile['suggested_topics'].extend([t.strip() for t in topic_list if t.strip()])
            
            key_stories = suggested_topics.get('keyStoriesOrMessages', '')
            if key_stories:
                profile['key_messages'].append(key_stories)
        
        # Extract social enrichment data if available
        social_enrichment = questionnaire.get('social_enrichment', {})
        if social_enrichment:
            if 'expertise_topics' in social_enrichment:
                profile['expertise_topics'].extend(social_enrichment['expertise_topics'])
            if 'key_messages' in social_enrichment:
                profile['key_messages'].extend(social_enrichment['key_messages'])
            if 'content_themes' in social_enrichment:
                profile['content_themes'].extend(social_enrichment['content_themes'])
        
        # Extract audience requirements
        at_a_glance = questionnaire.get('atAGlanceStats', {})
        if isinstance(at_a_glance, dict):
            profile['audience_requirements'] = {
                'email_subscribers': at_a_glance.get('emailSubscribers', ''),
                'years_experience': at_a_glance.get('yearsOfExperience', ''),
                'keynote_engagements': at_a_glance.get('keynoteEngagements', '')
            }
        
        # Extract media preferences
        media_exp = questionnaire.get('mediaExperience', {})
        if isinstance(media_exp, dict):
            previous_shows = media_exp.get('previousAppearances', [])
            if previous_shows:
                profile['media_preferences']['previous_show_types'] = [
                    show.get('showName', '') for show in previous_shows if isinstance(show, dict)
                ]
        
        # Extract promotion items
        promo_prefs = questionnaire.get('promotionPrefs', {})
        if isinstance(promo_prefs, dict):
            items = promo_prefs.get('itemsToPromote', '')
            if items:
                profile['promotion_items'].append(items)
        
        # Extract social proof
        social_proof = questionnaire.get('socialProof', {})
        if isinstance(social_proof, dict):
            profile['social_proof'] = {
                'testimonials': social_proof.get('testimonials', ''),
                'notable_stats': social_proof.get('notableStats', '')
            }
        
        # Remove duplicates and empty values
        profile['expertise_topics'] = list(set(filter(None, profile['expertise_topics'])))
        profile['suggested_topics'] = list(set(filter(None, profile['suggested_topics'])))
        profile['key_messages'] = list(filter(None, profile['key_messages']))
        profile['content_themes'] = list(set(filter(None, profile['content_themes'])))
        
        return profile

    async def _generate_enhanced_vetting_checklist(self, client_profile: Dict[str, Any], model_name: str) -> Optional[VettingChecklist]:
        """Generate a comprehensive vetting checklist using all questionnaire data."""
        # Create the prompt with properly escaped audience requirements
        # to avoid template variable issues
        audience_req_str = str(client_profile['audience_requirements']).replace('"', "'")
        
        prompt_template = """
        Based on the following comprehensive client profile, create a prioritized checklist of 5-7 BROAD THEMATIC criteria to evaluate potential podcasts.

        CRITICAL: The client's expertise often applies ACROSS INDUSTRIES and SECTORS, not just their specific niche.

        INSTRUCTIONS FOR CREATING CROSS-SECTORAL THEMATIC CRITERIA:

        1. USE THEMATIC ALIGNMENT, NOT INDUSTRY-SPECIFIC KEYWORDS:
           - If client discusses "proptech" → Criterion should match proptech in ANY real estate sector (residential, commercial, industrial, logistics)
           - If client discusses "zoning" → Criterion should match zoning/development/permitting in ANY context
           - If client discusses "pricing models" → Criterion should match pricing/revenue strategy in ANY industry
           - If client discusses "founder journey" → Criterion should match entrepreneurship stories in ANY field

        2. DO NOT ADD INDUSTRY QUALIFIERS:
           ❌ WRONG: "Discusses proptech within the logistics or storage industries"
           ✅ CORRECT: "Discusses proptech, real estate technology, or operations automation"

           ❌ WRONG: "Focuses on truck parking, IOS, or logistics real estate"
           ✅ CORRECT: "Focuses on real estate development, land monetization, or property management"

        3. RECOGNIZE TRANSFERABLE EXPERTISE:
           - Real estate development skills apply to ANY property type
           - Zoning/permitting knowledge transfers across all real estate
           - Proptech/automation concepts work in residential, commercial, industrial
           - Pricing models and revenue optimization are universal
           - Founder/entrepreneur journeys resonate regardless of industry

        4. FOCUS ON CONCEPTS, NOT KEYWORDS:
           - "Truck parking economics" is really about "specialized real estate asset classes"
           - "IOS site selection" is really about "development site analysis and zoning"
           - "Phone-based gate access" is really about "proptech and access control systems"

        Client Profile:
        {user_query}

        Create criteria that focus on:
        1. THEMATIC alignment with client's core expertise areas (MOST IMPORTANT - weight 5)
           - Use broad themes that apply across industries
           - Recognize cross-sectoral applicability
        2. Content themes match ANY of the client's topic categories (weight 4-5)
           - Don't require industry-specific context
        3. Target audience alignment based on content/description (weight 3-4)
        4. Promotional opportunities and format allowance (weight 3)
        5. Professional presentation based on description/titles (weight 2)

        AVOID or DE-EMPHASIZE criteria about:
        - Specific download numbers (data rarely available)
        - Social media follower counts (mostly missing)
        - Ratings/reviews (sparse data)
        - Publishing frequency metrics (low availability)
        - INDUSTRY-SPECIFIC REQUIREMENTS (e.g., "must focus on logistics")

        For each criterion, provide:
        - A BROAD, THEMATIC criterion that recognizes cross-sectoral expertise
        - Why it matters for this specific client
        - A weight from 1 (least important) to 5 (most important)

        EXAMPLES OF GOOD THEMATIC CRITERIA:
        - "Discusses real estate development, zoning, site selection, or land use strategies"
        - "Covers proptech, operations automation, or real estate technology solutions"
        - "Features entrepreneur/founder journeys, business scaling, or startup challenges"
        - "Explores pricing strategies, revenue models, or business monetization"

        Generate a JSON object that adheres to the VettingChecklist schema.
        """
        
        # Build the client profile details
        profile_details = f"""- Client Name: {client_profile.get('client_name', 'Client')}
        - Campaign Angles: {client_profile.get('campaign_angles', 'Not specified')}
        - Ideal Podcast Description: {client_profile['ideal_podcast_description']}
        - Expertise Topics: {', '.join(client_profile['expertise_topics'][:10])}
        - Suggested Discussion Topics: {', '.join(client_profile['suggested_topics'][:10])}
        - Key Messages: {'; '.join(client_profile['key_messages'][:3])}
        - Content Themes: {', '.join(client_profile['content_themes'][:5])}
        - Audience Requirements: {audience_req_str}
        - Previous Show Types: {', '.join(client_profile['media_preferences'].get('previous_show_types', [])[:5])}
        - Items to Promote: {'; '.join(client_profile['promotion_items'][:2])}"""
        
        try:
            checklist_obj = await self.ai_service.get_structured_data(
                prompt_template_str=prompt_template,
                user_query=profile_details,
                output_model=VettingChecklist,
                model=self.model_name,
                workflow="enhanced_vetting_checklist_generation"
            )
            return checklist_obj
        except Exception as e:
            logger.error(f"Failed to generate enhanced vetting checklist: {e}", exc_info=True)
            return None

    async def _gather_enhanced_podcast_evidence(self, media_id: int) -> str:
        """Gather comprehensive podcast data including episode themes and guest patterns."""
        media_record = await media_queries.get_media_by_id_from_db(media_id)
        if not media_record:
            return "No media data available."

        # Check if quality scores are missing and trigger async analysis if needed
        if not media_record.get('average_guest_caliber'):
            # Check if we have episodes that could be analyzed
            episodes_needing_analysis = await episode_queries.get_episodes_needing_analysis(media_id, limit=1)

            if episodes_needing_analysis:
                logger.info(f"Media {media_id} missing quality scores - triggering async analysis")
                # Trigger async quality update (non-blocking)
                import asyncio
                asyncio.create_task(self._trigger_quality_analysis_async(media_id))
            else:
                logger.info(f"Media {media_id} has no episodes available for quality analysis")

        episodes = await episode_queries.get_episodes_for_media_with_content(media_id)
        
        # Basic podcast info
        evidence_parts = [
            "=== PODCAST OVERVIEW ===",
            f"Podcast Name: {media_record.get('name')}",
            f"Description: {media_record.get('description')}",
            f"AI-Generated Description: {media_record.get('ai_description')}",
            f"Category: {media_record.get('category')}",
            f"Host(s): {', '.join(media_record.get('host_names') or [])}",
            f"Audience Size Estimate: {media_record.get('audience_size')}",
            f"ListenNotes Score: {media_record.get('listen_score')}",
            f"Social Followers: Twitter={media_record.get('twitter_followers')}, LinkedIn={media_record.get('linkedin_followers')}",
            f"Quality Score: {media_record.get('quality_score')}",
            f"Publishing Frequency: {media_record.get('publishing_frequency')}",
            f"Average Episode Length: {media_record.get('average_episode_length')} minutes",
            "",
            "=== CONTENT QUALITY METRICS ===",
            f"Average Guest Caliber: {media_record.get('average_guest_caliber', 'Not yet calculated')} / 100" if media_record.get('average_guest_caliber') else "Average Guest Caliber: Not yet calculated",
            f"Average Host Professionalism: {media_record.get('average_professionalism', 'Not yet calculated')} / 100" if media_record.get('average_professionalism') else "Average Host Professionalism: Not yet calculated",
            f"Content Depth Tier: {media_record.get('content_depth', 'unknown').upper()}" if media_record.get('content_depth') else "Content Depth Tier: Unknown",
            f"Quality Sample Size: {media_record.get('quality_sample_size', 0)} episodes analyzed"
        ]

        # Episode analysis with more detail
        if episodes:
            evidence_parts.append("\n=== RECENT EPISODES ANALYSIS ===")
            
            # Collect all themes and keywords for pattern analysis
            all_themes = []
            all_keywords = []
            guest_types = []
            
            for i, ep in enumerate(episodes[:5]):  # Analyze top 5 episodes
                evidence_parts.append(f"\nEpisode {i+1}:")
                evidence_parts.append(f"- Title: {ep.get('title')}")
                evidence_parts.append(f"- Published: {ep.get('published_at')}")
                evidence_parts.append(f"- Summary: {ep.get('ai_episode_summary') or ep.get('episode_summary')}")
                
                themes = ep.get('episode_themes', [])
                keywords = ep.get('episode_keywords', [])
                
                if themes:
                    evidence_parts.append(f"- Themes: {', '.join(themes)}")
                    all_themes.extend(themes)
                if keywords:
                    evidence_parts.append(f"- Keywords: {', '.join(keywords)}")
                    all_keywords.extend(keywords)
                
                # Extract guest type from title/summary if available
                guest_info = ep.get('guest_info')
                if guest_info:
                    evidence_parts.append(f"- Guest Type: {guest_info}")
                    guest_types.append(guest_info)
            
            # Add aggregated patterns
            if all_themes:
                theme_counts = {}
                for theme in all_themes:
                    theme_counts[theme] = theme_counts.get(theme, 0) + 1
                top_themes = sorted(theme_counts.items(), key=lambda x: x[1], reverse=True)[:10]
                evidence_parts.append(f"\nTop Recurring Themes: {', '.join([t[0] for t in top_themes])}")
            
            if all_keywords:
                keyword_counts = {}
                for keyword in all_keywords:
                    keyword_counts[keyword] = keyword_counts.get(keyword, 0) + 1
                top_keywords = sorted(keyword_counts.items(), key=lambda x: x[1], reverse=True)[:10]
                evidence_parts.append(f"Top Keywords: {', '.join([k[0] for k in top_keywords])}")
            
            if guest_types:
                evidence_parts.append(f"Typical Guest Types: {', '.join(set(guest_types))}")

        # Add enrichment data if available
        if media_record.get('enrichment_data'):
            evidence_parts.append("\n=== ENRICHMENT DATA ===")
            enrichment = media_record['enrichment_data']
            if isinstance(enrichment, dict):
                for key, value in enrichment.items():
                    if value and key not in ['raw_data', 'last_updated']:
                        evidence_parts.append(f"- {key.replace('_', ' ').title()}: {value}")

        return "\n".join(filter(None, evidence_parts))

    async def _score_with_topic_matching(
        self, 
        checklist: VettingChecklist, 
        evidence: str, 
        client_profile: Dict[str, Any],
        model_name: str
    ) -> Optional[VettingAnalysis]:
        """Enhanced scoring that specifically analyzes topic matching."""
        # Format checklist without curly braces that could be interpreted as template variables
        checklist_str = json.dumps(checklist.model_dump(), indent=2).replace('{', '{{').replace('}', '}}')
        
        prompt_template = """
        You are an expert podcast vetting analyst. Evaluate the following podcast based on the provided checklist and evidence, focusing primarily on CONTENT and TOPIC ALIGNMENT.

        {user_query}

        IMPORTANT SCORING GUIDELINES:

        1. CONTENT QUALITY SIGNALS - Pay special attention to:
           - Average Guest Caliber: 75+ indicates expert-level guests with deep knowledge
           - Average Host Professionalism: 75+ indicates skilled interviewing and preparation
           - Content Depth 'high': In-depth, expert-level discussions (very valuable)
           - Content Depth 'medium': Professional discussions (good fit)
           - Content Depth 'low': Surface-level discussions (may not be ideal)
           These metrics are based on actual episode analysis and provide reliable quality signals.

        2. CAMPAIGN ALIGNMENT:
           - Campaign Angles show the client's preferred positioning and messaging approach
           - Evaluate if the podcast's style and audience align with these campaign angles
           - Consider how the podcast could amplify the campaign's strategic direction

        3. BE GENEROUS - We want to surface opportunities, not be overly restrictive

        4. If audience metrics are missing (NULL), assume they're acceptable and focus on content

        5. Use this ADJUSTED scoring scale:
           - 0-20: No alignment or completely wrong fit
           - 21-40: Limited alignment, major topic mismatch
           - 41-60: Moderate alignment, some good overlap but gaps exist
           - 61-75: Good alignment, solid topic match with minor gaps
           - 76-85: Strong alignment, excellent topic match
           - 86-95: Near-perfect alignment (reserve for exceptional matches)
           - 96-100: Perfect alignment (extremely rare, only for exact matches)

        6. DEFAULT ASSUMPTIONS when data is missing:
           - If no audience size data → assume it's appropriate for the client
           - If no social media data → focus on content quality instead
           - If no ratings → evaluate based on description and episode titles
           - If no publishing frequency → check if they have recent episodes

        7. TOPIC MATCHING is MOST important:
           - Strong topic match alone should score 70-85
           - Even partial topic overlap should score 50-70
           - Give extra points for conceptual alignment, not just keyword matches

        8. Be encouraging - if a podcast could potentially work, lean toward higher scores

        Additionally, provide:
        - A topic_match_analysis (100-150 words): Brief analysis of topic alignment with client's expertise
        - A final_summary (90-120 words): Comprehensive assessment of overall fit explaining the score. PERSONALIZE this by mentioning the client by name. MUST explicitly discuss the podcast's quality metrics (guest caliber, host professionalism, content depth) and how they impact the recommendation. Include specific observations about the types of guests who appear and the depth of discussions based on the quality scores.

        IMPORTANT LENGTH REQUIREMENTS:
        - final_summary MUST be between 80-110 words - no more, no less
        - topic_match_analysis MUST be between 100-150 words
        - Be concise but comprehensive, focusing on key strengths and potential concerns

        REQUIRED in final_summary:
        - Client name (personalization)
        - Quality metrics assessment (guest caliber score, host professionalism, content depth)
        - Topic alignment conclusion
        - Overall recommendation with reasoning

        Generate a JSON object that adheres to the VettingAnalysis schema.
        """
        
        # Build the analysis context
        context = f"""**Client Profile:**
        - Client Name: {client_profile.get('client_name', 'Client')}
        - Campaign Angles: {client_profile.get('campaign_angles', 'Not specified')}

        **Client's Expertise Areas:**
        - Primary Expertise: {', '.join(client_profile['expertise_topics'])}
        - Suggested Topics: {', '.join(client_profile['suggested_topics'])}
        - Content Themes: {', '.join(client_profile['content_themes'][:5])}

        **Vetting Checklist:**
        {checklist_str}

        **Podcast Evidence:**
        ---
        {evidence}
        ---"""
        
        try:
            analysis_obj = await self.ai_service.get_structured_data(
                prompt_template_str=prompt_template,
                user_query=context,
                output_model=VettingAnalysis,
                model=model_name,
                workflow="enhanced_vetting_scoring"
            )
            return analysis_obj
        except Exception as e:
            logger.error(f"Failed to score podcast with topic matching: {e}", exc_info=True)
            return None

    def _calculate_final_weighted_score(self, analysis: VettingAnalysis, checklist: VettingChecklist) -> int:
        """Calculate the final weighted score out of 100."""
        total_score = 0
        total_weight = 0
        
        checklist_map = {item.criterion: item.weight for item in checklist.checklist}

        for score_item in analysis.scores:
            weight = checklist_map.get(score_item.criterion, 1)
            total_score += score_item.score * weight
            total_weight += weight
        
        if total_weight == 0:
            return 0

        normalized_score = total_score / total_weight
        return round(normalized_score)

    async def vet_match_enhanced(self, campaign_data: Dict[str, Any], media_id: int) -> Optional[Dict[str, Any]]:
        """Enhanced vetting that uses comprehensive questionnaire data."""
        try:
            # 1. Extract comprehensive client profile
            client_profile = self._extract_comprehensive_client_profile(campaign_data)
            
            if not client_profile['ideal_podcast_description'] and not client_profile['expertise_topics']:
                logger.warning(f"Campaign {campaign_data['campaign_id']} lacks sufficient data for vetting")
                return None

            # 2. Generate enhanced checklist
            checklist = await self._generate_enhanced_vetting_checklist(client_profile, self.model_name)
            if not checklist:
                return None

            # 3. Gather comprehensive evidence
            evidence = await self._gather_enhanced_podcast_evidence(media_id)

            # 4. Score with topic matching analysis
            analysis = await self._score_with_topic_matching(checklist, evidence, client_profile, self.model_name)
            if not analysis:
                return None

            # 5. Calculate final score
            final_score = self._calculate_final_weighted_score(analysis, checklist)

            # 6. Log word counts for monitoring (but don't truncate)
            final_summary_word_count = len(analysis.final_summary.split())
            topic_analysis_word_count = len(analysis.topic_match_analysis.split())
            
            if final_summary_word_count > 300:
                logger.info(f"Final summary has {final_summary_word_count} words (target: 200-300)")
            if topic_analysis_word_count > 150:
                logger.info(f"Topic analysis has {topic_analysis_word_count} words (target: 100-150)")

            # 7. Compile comprehensive results (using original text, no truncation)
            vetting_results = {
                "vetting_score": final_score,
                "vetting_reasoning": analysis.final_summary,
                "topic_match_analysis": analysis.topic_match_analysis,
                "vetting_checklist": checklist.model_dump(),
                "vetting_criteria_scores": [
                    {
                        "criterion": score.criterion,
                        "score": score.score,
                        "justification": score.justification
                    } for score in analysis.scores
                ],
                "client_expertise_matched": client_profile['expertise_topics'][:10]  # Top 10 for storage
                # Note: last_vetted_at is handled by the database with vetted_at = NOW()
            }
            
            return vetting_results
            
        except Exception as e:
            logger.error(f"Error in enhanced vetting for media {media_id}: {e}", exc_info=True)
            return None
    
    async def vet_match(self, campaign_data: Dict[str, Any], media_id: int) -> Optional[Dict[str, Any]]:
        """Compatibility method that calls vet_match_enhanced."""
        # Ensure we have minimum required data
        if not campaign_data:
            logger.error("No campaign data provided for vetting")
            return None
            
        # If no ideal_podcast_description and no questionnaire, we can't vet
        if not campaign_data.get('ideal_podcast_description') and not campaign_data.get('questionnaire_responses'):
            logger.warning(f"Campaign {campaign_data.get('campaign_id')} lacks both ideal_podcast_description and questionnaire_responses")
            return None
            
        return await self.vet_match_enhanced(campaign_data, media_id)

    async def _trigger_quality_analysis_async(self, media_id: int):
        """
        Trigger quality score update in background without blocking vetting.
        Uses targeted quality updater (not full enrichment) to avoid wasting AI calls.

        This ensures future vettings for this podcast will have quality scores available.
        """
        try:
            logger.info(f"Starting async quality analysis for media {media_id}")
            result = await update_media_quality_scores(media_id)

            logger.info(
                f"Quality analysis complete for media {media_id}: "
                f"{result['episodes_analyzed']} episodes analyzed, "
                f"sample size: {result['quality_aggregates'].get('quality_sample_size', 0)}"
            )
        except Exception as e:
            logger.error(f"Error in async quality analysis for media {media_id}: {e}", exc_info=True)

    async def vet_media_for_campaign(self, media_id: int, campaign_data: Dict[str, Any]) -> Dict[str, Any]:
        """Compatibility method with reversed parameters."""
        result = await self.vet_match_enhanced(campaign_data, media_id)
        if result:
            return {
                'status': 'success',
                'vetting_score': result.get('vetting_score', 0),
                'vetting_reasoning': result.get('vetting_reasoning', ''),
                'vetting_checklist': result.get('vetting_checklist', {}),
                'topic_match_analysis': result.get('topic_match_analysis', ''),
                'client_expertise_matched': result.get('client_expertise_matched', [])
            }
        else:
            return {
                'status': 'failed',
                'vetting_score': 0,
                'error': 'Vetting failed to produce results'
            }