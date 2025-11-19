# podcast_outreach/services/discovery/keyword_expansion_service.py

import logging
import uuid
import json
from typing import List, Dict, Any, Optional, Set
from datetime import datetime, timezone

from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import match_suggestions as match_queries
from podcast_outreach.database.queries import media as media_queries
from podcast_outreach.database.queries import campaign_media_discoveries as cmd_queries
from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.services.ai.gemini_client import GeminiService

logger = logging.getLogger(__name__)


class KeywordExpansionService:
    """
    Service to dynamically generate new keywords for campaigns that have exhausted
    their current keyword list but still have remaining match quota.

    Uses AI to analyze:
    1. Campaign content (bio, angles, questionnaire)
    2. Successful matches (what worked well)
    3. High-scoring discoveries (relevance patterns)
    4. Related topics and semantic variations
    """

    # Configuration
    MAX_EXPANSION_ROUNDS = 5  # Maximum number of keyword expansion rounds
    KEYWORDS_PER_EXPANSION = 15  # Number of new keywords to generate per round
    MIN_KEYWORD_LENGTH = 3  # Minimum keyword length
    SIMILARITY_THRESHOLD = 0.85  # Avoid keywords too similar to existing ones

    def __init__(self):
        self.gemini_service = GeminiService()

    async def should_expand_keywords(self, campaign_id: uuid.UUID) -> Dict[str, Any]:
        """
        Check if a campaign should have its keywords expanded.

        Returns dict with:
        - should_expand: bool
        - reason: str
        - expansion_count: int
        - remaining_matches: int
        """
        try:
            pool = await get_db_pool()
            async with pool.acquire() as conn:
                result = await conn.fetchrow("""
                    SELECT
                        c.campaign_keywords,
                        c.discovered_keywords,
                        c.auto_discovery_progress,
                        cp.current_weekly_matches,
                        cp.weekly_match_allowance,
                        cp.weekly_match_allowance - cp.current_weekly_matches as remaining_matches
                    FROM campaigns c
                    JOIN people p ON c.person_id = p.person_id
                    JOIN client_profiles cp ON p.person_id = cp.person_id
                    WHERE c.campaign_id = $1
                """, campaign_id)

                if not result:
                    return {
                        "should_expand": False,
                        "reason": "Campaign not found",
                        "expansion_count": 0,
                        "remaining_matches": 0
                    }

                campaign_keywords = result['campaign_keywords'] or []
                discovered_keywords = result['discovered_keywords'] or []
                remaining_matches = result['remaining_matches'] or 0

                # Get expansion count from progress
                progress = result['auto_discovery_progress'] or {}
                # Handle JSONB which might be returned as string
                if isinstance(progress, str):
                    import json
                    try:
                        progress = json.loads(progress)
                    except:
                        progress = {}
                expansion_count = progress.get('keyword_expansion_count', 0) if isinstance(progress, dict) else 0

                # Check if all keywords have been discovered
                all_discovered = len(campaign_keywords) > 0 and \
                               all(kw in discovered_keywords for kw in campaign_keywords)

                # Decision logic
                should_expand = (
                    all_discovered and  # All current keywords exhausted
                    remaining_matches > 0 and  # Still has match quota
                    expansion_count < self.MAX_EXPANSION_ROUNDS  # Not exceeded max expansions
                )

                reason = ""
                if should_expand:
                    reason = f"All {len(campaign_keywords)} keywords discovered, {remaining_matches} matches remaining"
                elif not all_discovered:
                    reason = "Keywords not yet exhausted"
                elif remaining_matches <= 0:
                    reason = "No remaining match quota"
                elif expansion_count >= self.MAX_EXPANSION_ROUNDS:
                    reason = f"Max expansion rounds reached ({self.MAX_EXPANSION_ROUNDS})"

                return {
                    "should_expand": should_expand,
                    "reason": reason,
                    "expansion_count": expansion_count,
                    "remaining_matches": remaining_matches,
                    "keywords_count": len(campaign_keywords),
                    "discovered_count": len(discovered_keywords)
                }

        except Exception as e:
            logger.error(f"Error checking if campaign {campaign_id} should expand keywords: {e}")
            return {
                "should_expand": False,
                "reason": f"Error: {str(e)}",
                "expansion_count": 0,
                "remaining_matches": 0
            }

    async def generate_expansion_keywords(
        self,
        campaign_id: uuid.UUID,
        previous_keywords: List[str],
        campaign_data: Optional[Dict[str, Any]] = None
    ) -> List[str]:
        """
        Generate new keywords for discovery based on campaign context and previous success.

        Args:
            campaign_id: Campaign UUID
            previous_keywords: Keywords already used
            campaign_data: Optional campaign data (if not provided, will fetch)

        Returns:
            List of new keywords to try
        """
        try:
            # Fetch campaign data if not provided
            if not campaign_data:
                campaign_data = await campaign_queries.get_campaign_by_id(campaign_id)
                if not campaign_data:
                    logger.error(f"Campaign {campaign_id} not found")
                    return []

            # Analyze what's worked well
            success_analysis = await self._analyze_successful_patterns(campaign_id)

            # Build context for LLM
            context = await self._build_keyword_generation_context(
                campaign_data,
                previous_keywords,
                success_analysis
            )

            # Generate new keywords using LLM
            new_keywords = await self._generate_keywords_with_llm(context)

            # Filter and validate keywords
            filtered_keywords = self._filter_keywords(
                new_keywords,
                previous_keywords
            )

            logger.info(
                f"Generated {len(filtered_keywords)} new keywords for campaign {campaign_id} "
                f"(expansion round {success_analysis.get('expansion_count', 0) + 1})"
            )

            return filtered_keywords

        except Exception as e:
            logger.error(f"Error generating expansion keywords for campaign {campaign_id}: {e}")
            return []

    async def _analyze_successful_patterns(self, campaign_id: uuid.UUID) -> Dict[str, Any]:
        """
        Analyze what types of matches and discoveries have been successful.

        Returns insights about:
        - High-scoring matches and their topics
        - Client-approved matches (from review tasks)
        - Common themes in successful matches
        - Episode topics that resonated
        """
        try:
            pool = await get_db_pool()
            async with pool.acquire() as conn:
                # Get high-scoring matches (vetting_score >= 70)
                high_score_matches = await conn.fetch("""
                    SELECT
                        m.name as podcast_name,
                        m.description,
                        m.ai_description,
                        m.category,
                        ms.vetting_score,
                        ms.vetting_reasoning,
                        ms.client_approved,
                        cmd.discovery_keyword,
                        'high_score' as source
                    FROM match_suggestions ms
                    JOIN media m ON ms.media_id = m.media_id
                    LEFT JOIN campaign_media_discoveries cmd ON
                        cmd.campaign_id = ms.campaign_id AND cmd.media_id = ms.media_id
                    WHERE ms.campaign_id = $1
                    AND ms.vetting_score >= 70
                    ORDER BY ms.vetting_score DESC
                    LIMIT 10
                """, campaign_id)

                # Get client-approved matches (regardless of score)
                # These are matches the client explicitly approved via review tasks
                approved_matches = await conn.fetch("""
                    SELECT DISTINCT
                        m.name as podcast_name,
                        m.description,
                        m.ai_description,
                        m.category,
                        ms.vetting_score,
                        ms.vetting_reasoning,
                        ms.client_approved,
                        cmd.discovery_keyword,
                        'client_approved' as source
                    FROM match_suggestions ms
                    JOIN media m ON ms.media_id = m.media_id
                    LEFT JOIN campaign_media_discoveries cmd ON
                        cmd.campaign_id = ms.campaign_id AND cmd.media_id = ms.media_id
                    LEFT JOIN review_tasks rt ON
                        rt.related_id = ms.match_id
                        AND rt.task_type = 'match_suggestion'
                        AND rt.campaign_id = ms.campaign_id
                    WHERE ms.campaign_id = $1
                    AND (
                        ms.client_approved = TRUE
                        OR rt.status = 'approved'
                        OR ms.status IN ('approved', 'pitch_generated', 'pitch_sent')
                    )
                    ORDER BY ms.vetting_score DESC NULLS LAST
                    LIMIT 15
                """, campaign_id)

                # Get expansion count from campaign progress
                progress = await conn.fetchval("""
                    SELECT auto_discovery_progress
                    FROM campaigns
                    WHERE campaign_id = $1
                """, campaign_id)

                expansion_count = 0
                if progress:
                    # Handle JSONB which might be returned as string
                    if isinstance(progress, str):
                        import json
                        try:
                            progress = json.loads(progress)
                        except:
                            progress = {}
                    expansion_count = progress.get('keyword_expansion_count', 0) if isinstance(progress, dict) else 0

                # Combine and deduplicate matches (prioritize approved matches)
                all_matches = {}

                # First add approved matches (higher priority)
                for match in approved_matches:
                    key = match['podcast_name']
                    all_matches[key] = match

                # Then add high-score matches if not already present
                for match in high_score_matches:
                    key = match['podcast_name']
                    if key not in all_matches:
                        all_matches[key] = match

                combined_matches = list(all_matches.values())

                # Extract successful keywords and themes
                successful_keywords = []
                successful_topics = []
                approved_keywords = []  # Keywords from approved matches

                for match in combined_matches:
                    if match['discovery_keyword']:
                        successful_keywords.append(match['discovery_keyword'])

                        # Track keywords from client-approved matches separately
                        if match['source'] == 'client_approved' or match.get('client_approved'):
                            approved_keywords.append(match['discovery_keyword'])

                    # Extract topics from descriptions
                    if match['category']:
                        successful_topics.append(match['category'])

                # Get counts for reporting
                approved_count = len([m for m in combined_matches if m['source'] == 'client_approved' or m.get('client_approved')])
                high_score_count = len([m for m in combined_matches if m['source'] == 'high_score'])

                return {
                    "total_successful_matches": len(combined_matches),
                    "high_score_count": high_score_count,
                    "approved_count": approved_count,
                    "successful_keywords": list(set(successful_keywords)),
                    "approved_keywords": list(set(approved_keywords)),  # NEW: Keywords from approved matches
                    "successful_topics": list(set(successful_topics)),
                    "expansion_count": expansion_count,
                    "sample_matches": [
                        {
                            "name": m['podcast_name'],
                            "score": float(m['vetting_score']) if m['vetting_score'] else 0,
                            "keyword": m['discovery_keyword'],
                            "source": m['source'],
                            "approved": m.get('client_approved', False)
                        }
                        for m in sorted(
                            combined_matches[:8],
                            key=lambda x: (x.get('client_approved', False), x.get('vetting_score', 0)),
                            reverse=True
                        )
                    ]
                }

        except Exception as e:
            logger.error(f"Error analyzing successful patterns for campaign {campaign_id}: {e}")
            return {
                "total_successful_matches": 0,
                "high_score_count": 0,
                "approved_count": 0,
                "successful_keywords": [],
                "approved_keywords": [],
                "successful_topics": [],
                "expansion_count": 0,
                "sample_matches": []
            }

    async def _build_keyword_generation_context(
        self,
        campaign_data: Dict[str, Any],
        previous_keywords: List[str],
        success_analysis: Dict[str, Any]
    ) -> str:
        """Build comprehensive context for LLM keyword generation."""

        # Extract campaign content
        bio = campaign_data.get('campaign_bio', 'Not available')
        angles = campaign_data.get('campaign_angles', 'Not available')
        ideal_description = campaign_data.get('ideal_podcast_description', 'Not available')

        # Get questionnaire data if available
        questionnaire = campaign_data.get('questionnaire_responses', {})

        # Handle JSONB that might be returned as string
        if isinstance(questionnaire, str):
            try:
                questionnaire = json.loads(questionnaire)
            except json.JSONDecodeError:
                logger.warning(f"Failed to parse questionnaire_responses as JSON, using empty dict")
                questionnaire = {}

        # Extract comprehensive questionnaire data
        expertise = ""
        about_work = ""
        achievements = ""
        preferred_topics = ""
        key_messages = ""
        frequent_questions = ""
        love_to_be_asked = ""
        notable_stats = ""
        items_to_promote = ""

        if questionnaire and isinstance(questionnaire, dict):
            # Professional Bio
            prof_bio = questionnaire.get('professionalBio', {})
            if isinstance(prof_bio, dict):
                expertise = prof_bio.get('expertiseTopics', '')
                about_work = prof_bio.get('aboutWork', '')
                achievements = prof_bio.get('achievements', '')

            # Suggested Topics (CRITICAL - client's preferred discussion areas)
            suggested = questionnaire.get('suggestedTopics', {})
            if isinstance(suggested, dict):
                preferred_topics = suggested.get('topics', '')
                key_messages = suggested.get('keyStoriesOrMessages', '')

            # Sample Questions (ideal interview topics)
            questions = questionnaire.get('sampleQuestions', {})
            if isinstance(questions, dict):
                frequent_questions = questions.get('frequentlyAsked', '')
                love_to_be_asked = questions.get('loveToBeAsked', '')

            # Social Proof
            social = questionnaire.get('socialProof', {})
            if isinstance(social, dict):
                notable_stats = social.get('notableStats', '')

            # Promotion Preferences
            promo = questionnaire.get('promotionPrefs', {})
            if isinstance(promo, dict):
                items_to_promote = promo.get('itemsToPromote', '')

        # Build context
        # Note: Gemini 2.0 Flash supports 1M tokens (~4M chars), so we can be generous with context
        context = f"""
# Campaign Context for Keyword Expansion

## Campaign Information
**Bio**: {bio[:2000]}{"..." if len(bio) > 2000 else ""}

**Angles** (ALL positioning angles - HIGH PRIORITY):
{angles[:10000]}{"..." if len(angles) > 10000 else ""}

**Ideal Podcast Description**: {ideal_podcast_description}

## Client's Expertise & Professional Focus
**Areas of Expertise**: {expertise}

**About Their Work**: {about_work[:1000] if about_work else 'Not provided'}{"..." if about_work and len(about_work) > 1000 else ""}

**Key Achievements**: {achievements[:1000] if achievements else 'Not provided'}{"..." if achievements and len(achievements) > 1000 else ""}

## Client's Preferred Topics (HIGH PRIORITY - What They Want to Discuss)
**Suggested Topics**: {preferred_topics[:2000] if preferred_topics else 'Not provided'}{"..." if preferred_topics and len(preferred_topics) > 2000 else ""}

**Key Stories & Messages**: {key_messages[:2000] if key_messages else 'Not provided'}{"..." if key_messages and len(key_messages) > 2000 else ""}

## Ideal Interview Topics
**Questions They Love to Be Asked**: {love_to_be_asked[:1500] if love_to_be_asked else 'Not provided'}{"..." if love_to_be_asked and len(love_to_be_asked) > 1500 else ""}

**Frequently Asked Questions**: {frequent_questions[:1500] if frequent_questions else 'Not provided'}{"..." if frequent_questions and len(frequent_questions) > 1500 else ""}

## Additional Context
**Notable Stats/Achievements**: {notable_stats[:800] if notable_stats else 'Not provided'}{"..." if notable_stats and len(notable_stats) > 800 else ""}

**Items to Promote**: {items_to_promote[:800] if items_to_promote else 'Not provided'}{"..." if items_to_promote and len(items_to_promote) > 800 else ""}

## Previous Discovery Keywords (Round {success_analysis.get('expansion_count', 0)})
{', '.join(previous_keywords[:30])}

## What Worked Well
**Total Successful Matches**: {success_analysis.get('total_successful_matches', 0)} podcasts
**High-Scoring Matches**: {success_analysis.get('high_score_count', 0)} podcasts scored 70+
**Client-Approved Matches**: {success_analysis.get('approved_count', 0)} podcasts approved by client

**All Successful Keywords**: {', '.join(success_analysis.get('successful_keywords', [])[:15])}

**CLIENT-APPROVED Keywords** (High Priority - These led to client approvals):
{', '.join(success_analysis.get('approved_keywords', [])[:10]) if success_analysis.get('approved_keywords') else 'None yet'}

**Successful Topics/Categories**: {', '.join(success_analysis.get('successful_topics', [])[:12])}

**Top Matches** (✓ = client approved):
"""

        for match in success_analysis.get('sample_matches', []):
            approval_marker = "✓" if match.get('approved') else " "
            source_label = "APPROVED" if match.get('source') == 'client_approved' else "HIGH-SCORE"
            context += f"\n{approval_marker} [{source_label}] {match['name']} (score: {match['score']}, keyword: '{match['keyword']}')"

        return context

    async def _generate_keywords_with_llm(self, context: str) -> List[str]:
        """Use LLM to generate new, semantically related keywords."""

        prompt = f"""
{context}

## Task: Generate New Discovery Keywords

Based on the campaign information and what has worked well so far, generate {self.KEYWORDS_PER_EXPANSION} NEW keywords for discovering relevant podcasts.

**IMPORTANT PRIORITIES** (in order):
1. **Client's Preferred Topics**: Pay special attention to their suggested topics, key stories/messages, and questions they love to be asked. These are direct signals of what they want to discuss.
2. **Client-Approved Keywords**: These are proven successful matches. The client explicitly chose these podcasts.
3. **High-Scoring Matches**: These had strong algorithmic fit with the client's expertise.

**Requirements**:
1. Keywords should be DIFFERENT from previous keywords but semantically related
2. **STRONGLY PRIORITIZE** keywords derived from client's preferred topics and key stories
3. Expand around client-approved keywords and successful match patterns
4. Consider the client's unique positioning (key messages, notable achievements)
5. Explore topics related to their ideal interview questions
6. Think about podcasts where they could discuss their items to promote
7. Include both broad industry terms and specific niche topics
8. Focus on topics the client could speak about as a guest
9. Consider related industries, adjacent expertise areas, and complementary topics
10. Use insights from successful matches to validate new directions

**Do NOT repeat previous keywords**. Think about:
- Related industries and sectors
- Adjacent expertise areas
- Complementary topics
- Different audience segments
- Alternative terminology
- Specific sub-niches
- Cross-industry applications

**Format**: Return ONLY a comma-separated list of exactly {self.KEYWORDS_PER_EXPANSION} keywords, no numbering, quotes, or additional text.

Example: leadership development, executive coaching, organizational culture, team dynamics, workplace psychology

Your {self.KEYWORDS_PER_EXPANSION} new keywords:
"""

        try:
            response = await self.gemini_service.create_message(
                prompt=prompt,
                workflow="keyword_expansion"
            )

            if not response:
                logger.warning("Empty response from LLM for keyword generation")
                return []

            # Parse keywords from response
            keywords = [k.strip() for k in response.split(',') if k.strip()]

            # Clean up keywords
            keywords = [k.strip('"\'').strip() for k in keywords]
            keywords = [k for k in keywords if k and len(k) >= self.MIN_KEYWORD_LENGTH]

            logger.info(f"LLM generated {len(keywords)} raw keywords")
            return keywords

        except Exception as e:
            logger.error(f"Error generating keywords with LLM: {e}")
            return []

    def _filter_keywords(
        self,
        new_keywords: List[str],
        previous_keywords: List[str]
    ) -> List[str]:
        """
        Filter keywords to ensure quality and avoid duplicates.

        - Remove exact duplicates
        - Remove very similar keywords
        - Ensure minimum length
        - Limit to configured count
        """
        filtered = []
        previous_lower = [kw.lower() for kw in previous_keywords]

        for keyword in new_keywords:
            keyword_lower = keyword.lower()

            # Skip if too short
            if len(keyword) < self.MIN_KEYWORD_LENGTH:
                continue

            # Skip exact duplicates
            if keyword_lower in previous_lower:
                logger.debug(f"Skipping duplicate keyword: {keyword}")
                continue

            # Skip if already in filtered list
            if keyword_lower in [k.lower() for k in filtered]:
                continue

            # Check for very similar keywords (substring match)
            too_similar = False
            for prev_kw in previous_keywords:
                if keyword_lower in prev_kw.lower() or prev_kw.lower() in keyword_lower:
                    if len(keyword_lower) > 5 and len(prev_kw) > 5:  # Allow short keywords
                        too_similar = True
                        logger.debug(f"Skipping similar keyword: {keyword} (similar to {prev_kw})")
                        break

            if not too_similar:
                filtered.append(keyword)

        # Limit to configured count
        return filtered[:self.KEYWORDS_PER_EXPANSION]

    async def update_campaign_with_expanded_keywords(
        self,
        campaign_id: uuid.UUID,
        new_keywords: List[str],
        expansion_round: int
    ) -> bool:
        """
        Update campaign with newly generated keywords and track expansion metadata.

        Args:
            campaign_id: Campaign UUID
            new_keywords: List of new keywords to add
            expansion_round: Current expansion round number

        Returns:
            True if successful, False otherwise
        """
        try:
            # Get current campaign data
            campaign = await campaign_queries.get_campaign_by_id(campaign_id)
            if not campaign:
                logger.error(f"Campaign {campaign_id} not found")
                return False

            # Get current keywords
            current_keywords = campaign.get('campaign_keywords', [])

            # Add new keywords
            all_keywords = list(set(current_keywords + new_keywords))

            # Update progress metadata
            progress = campaign.get('auto_discovery_progress', {})
            progress['keyword_expansion_count'] = expansion_round
            progress['last_expansion_at'] = datetime.now(timezone.utc).isoformat()
            progress['keywords_added_round_' + str(expansion_round)] = new_keywords

            # Update campaign
            update_data = {
                'campaign_keywords': all_keywords,
                'auto_discovery_progress': progress
            }

            updated = await campaign_queries.update_campaign(campaign_id, update_data)

            if updated:
                logger.info(
                    f"Campaign {campaign_id} updated with {len(new_keywords)} new keywords "
                    f"(total: {len(all_keywords)}, round: {expansion_round})"
                )
                return True
            else:
                logger.error(f"Failed to update campaign {campaign_id} with new keywords")
                return False

        except Exception as e:
            logger.error(f"Error updating campaign {campaign_id} with expanded keywords: {e}")
            return False
