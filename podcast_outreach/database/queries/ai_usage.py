# podcast_outreach/database/queries/ai_usage.py

import logging
import asyncio
from typing import Any, Dict, Optional, List
from datetime import datetime, date, timedelta
import uuid

from podcast_outreach.database.connection import get_db_pool, get_background_task_pool

logger = logging.getLogger(__name__)

async def log_ai_usage_in_db(log_data: Dict[str, Any], max_retries: int = 3) -> Optional[Dict[str, Any]]:
    """
    Logs AI usage data into the ai_usage_logs table with retry mechanism.
    
    IMPORTANT: This function uses get_background_task_pool() instead of get_db_pool()
    because AI usage logging is often called from background tasks (transcription,
    analysis, etc.). Using the frontend pool can cause timeout errors and connection
    conflicts since it has shorter timeouts (60s vs 30min).
    
    See: Database connection issues fix - 2025-06-20

    Args:
        log_data: Dictionary containing usage details.
                  Expected keys: workflow, model, tokens_in, tokens_out, total_tokens,
                  cost, execution_time_sec, endpoint, related_pitch_gen_id (optional),
                  related_campaign_id (optional), related_media_id (optional).
        max_retries: Maximum number of retry attempts for connection failures.

    Returns:
        The created log record as a dictionary, or None on failure.
    """
    query = """
    INSERT INTO ai_usage_logs (
        timestamp, workflow, model, tokens_in, tokens_out, total_tokens,
        cost, execution_time_sec, endpoint, related_pitch_gen_id,
        related_campaign_id, related_media_id
    ) VALUES (
        $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12
    ) RETURNING *;
    """
    
    for attempt in range(max_retries + 1):
        try:
            # Use background task pool for AI operations to prevent timeout errors
            pool = await get_background_task_pool()
            async with pool.acquire() as conn:
                row = await conn.fetchrow(
                    query,
                    log_data.get('timestamp', datetime.utcnow()),
                    log_data['workflow'],
                    log_data['model'],
                    log_data['tokens_in'],
                    log_data['tokens_out'],
                    log_data['total_tokens'],
                    log_data['cost'],
                    log_data['execution_time_sec'],
                    log_data.get('endpoint'),
                    log_data.get('related_pitch_gen_id'),
                    log_data.get('related_campaign_id'),
                    log_data.get('related_media_id')
                )
                if row:
                    logger.debug(f"AI usage logged: {row['log_id']} for workflow {row['workflow']}")
                    return dict(row)
                return None
        except Exception as e:
            if attempt < max_retries and "connection is closed" in str(e).lower():
                logger.warning(f"Connection closed during AI usage logging (attempt {attempt + 1}/{max_retries + 1}), retrying...")
                # Force background task pool reset and retry (not frontend pool)
                from podcast_outreach.database.connection import reset_background_task_pool
                try:
                    await reset_background_task_pool()
                except:
                    pass  # If reset fails, continue with retry anyway
                await asyncio.sleep(0.5)  # Brief delay before retry
                continue
            else:
                logger.exception(f"Error logging AI usage to DB for workflow {log_data.get('workflow')}: {e}")
                return None  # Return None instead of raising to allow process to continue
    
    return None

async def get_ai_usage_logs(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    related_pitch_gen_id: Optional[int] = None,
    related_campaign_id: Optional[uuid.UUID] = None,
    related_media_id: Optional[int] = None,
    group_by_column: Optional[str] = None
) -> List[Dict[str, Any]]:
    """
    Fetches AI usage logs, with optional filtering and grouping.
    If group_by_column is provided, returns aggregated data.
    """
    base_query = """
    SELECT
        {select_columns}
    FROM ai_usage_logs
    WHERE 1=1
    """
    
    where_clauses = []
    query_params = []
    param_idx = 1

    if start_date:
        where_clauses.append(f"timestamp >= ${param_idx}")
        query_params.append(start_date)
        param_idx += 1
    if end_date:
        where_clauses.append(f"timestamp < ${param_idx}") # Use < for end_date to include full day
        query_params.append(end_date + timedelta(days=1))
        param_idx += 1
    if related_pitch_gen_id:
        where_clauses.append(f"related_pitch_gen_id = ${param_idx}")
        query_params.append(related_pitch_gen_id)
        param_idx += 1
    if related_campaign_id:
        where_clauses.append(f"related_campaign_id = ${param_idx}")
        query_params.append(related_campaign_id)
        param_idx += 1
    if related_media_id:
        where_clauses.append(f"related_media_id = ${param_idx}")
        query_params.append(related_media_id)
        param_idx += 1

    if where_clauses:
        base_query += " AND " + " AND ".join(where_clauses)

    if group_by_column and group_by_column in ['workflow', 'model', 'endpoint', 'related_pitch_gen_id', 'related_campaign_id', 'related_media_id']:
        select_cols = f"""
            {group_by_column},
            COUNT(*) AS calls,
            SUM(tokens_in) AS tokens_in,
            SUM(tokens_out) AS tokens_out,
            SUM(total_tokens) AS total_tokens,
            SUM(cost) AS cost,
            AVG(execution_time_sec) AS avg_execution_time_sec
        """
        group_by_clause = f" GROUP BY {group_by_column} ORDER BY {group_by_column}"
    else:
        select_cols = "*"
        group_by_clause = " ORDER BY timestamp DESC"

    final_query = base_query.format(select_columns=select_cols) + group_by_clause

    try:
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(final_query, *query_params)
            return [dict(row) for row in rows]
    except Exception as e:
        logger.exception(f"Error fetching AI usage logs: {e}")
        return []

async def get_total_ai_usage(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    related_pitch_gen_id: Optional[int] = None,
    related_campaign_id: Optional[uuid.UUID] = None,
    related_media_id: Optional[int] = None
) -> Dict[str, Any]:
    """
    Calculates total AI usage (tokens, cost, calls) for a given period/entity.
    """
    query = """
    SELECT
        COUNT(*) AS total_calls,
        SUM(tokens_in) AS total_tokens_in,
        SUM(tokens_out) AS total_tokens_out,
        SUM(total_tokens) AS total_tokens,
        SUM(cost) AS total_cost,
        SUM(execution_time_sec) AS total_execution_time_sec
    FROM ai_usage_logs
    WHERE 1=1
    """
    
    where_clauses = []
    query_params = []
    param_idx = 1

    if start_date:
        where_clauses.append(f"timestamp >= ${param_idx}")
        query_params.append(start_date)
        param_idx += 1
    if end_date:
        where_clauses.append(f"timestamp < ${param_idx}")
        query_params.append(end_date + timedelta(days=1))
        param_idx += 1
    if related_pitch_gen_id:
        where_clauses.append(f"related_pitch_gen_id = ${param_idx}")
        query_params.append(related_pitch_gen_id)
        param_idx += 1
    if related_campaign_id:
        where_clauses.append(f"related_campaign_id = ${param_idx}")
        query_params.append(related_campaign_id)
        param_idx += 1
    if related_media_id:
        where_clauses.append(f"related_media_id = ${param_idx}")
        query_params.append(related_media_id)
        param_idx += 1

    if where_clauses:
        query += " AND " + " AND ".join(where_clauses)

    try:
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(query, *query_params)
            return dict(row) if row else {
                'total_calls': 0, 'total_tokens_in': 0, 'total_tokens_out': 0,
                'total_tokens': 0, 'total_cost': 0.0, 'total_execution_time_sec': 0.0
            }
    except Exception as e:
        logger.exception(f"Error getting total AI usage: {e}")
        return {
            'total_calls': 0, 'total_tokens_in': 0, 'total_tokens_out': 0,
            'total_tokens': 0, 'total_cost': 0.0, 'total_execution_time_sec': 0.0
        }

async def get_campaign_cost_breakdown(
    campaign_id: uuid.UUID,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None
) -> Dict[str, Any]:
    """
    Get complete end-to-end AI cost breakdown for a campaign.
    Includes discovery, vetting, and pitching costs with detailed workflow breakdowns.

    Args:
        campaign_id: UUID of the campaign to analyze
        start_date: Optional start date for filtering
        end_date: Optional end date for filtering

    Returns:
        Dictionary containing:
        - campaign_id: Campaign UUID
        - total_ai_cost: Total AI cost across all workflows
        - cost_breakdown: Costs grouped by stage (discovery, vetting, pitching, other)
        - workflow_details: Detailed breakdown by individual workflow
        - metrics: Key metrics (podcasts processed, pitches generated, avg costs)
        - date_range: Start and end dates used for filtering
    """
    try:
        # Get all AI usage for this campaign, grouped by workflow
        workflow_logs = await get_ai_usage_logs(
            related_campaign_id=campaign_id,
            start_date=start_date,
            end_date=end_date,
            group_by_column='workflow'
        )

        # Workflow categorization - maps workflows to their stages
        workflow_categories = {
            'discovery': [
                'external_discovery_query_analysis',
                'podcast_description_generation',
                'podcast_info_discovery',
                'keyword_expansion',
                'keyword_refinement_podcast',
                'generate_listennotes_genre_ids',
                'generate_podscan_category_ids',
                'ideal_podcast_generation',
                'ai_description_generation'
            ],
            'vetting': [
                'determine_fit_qualitative',
                'vetting_score',
                'match_scoring',
                'episode_analysis',
                'enhanced_vetting_checklist_generation',
                'enhanced_vetting_scoring',
                'podcast_level_analysis'
            ],
            'pitching': [
                'pitch_generation_body',
                'pitch_generation_subject',
                'pitch_generation',
                'followup_generation'
            ],
            'enrichment': [
                'host_name_enrichment',
                'host_extraction',
                'guest_enrichment',
                'guest_extraction',
                'episode_transcription',
                'podcast_transcript_analysis',
                'episode_embedding',
                'episode_chunk_embedding',
                'podcast_embedding',
                'campaign_embedding',
                'media_kit_generation',
                'media_kit_keywords',
                'media_kit_tagline',
                'media_kit_at_a_glance',
                'media_kit_bio',
                'media_kit_talking_points',
                'media_kit_sample_questions',
                'media_kit_testimonials',
                'media_kit_introduction',
                'media_kit_key_achievements',
                'media_kit_short_bio_from_long',
                'media_kit_summary_bio_from_long'
            ]
        }

        # Initialize cost breakdown structure
        cost_breakdown = {
            'discovery': {'workflows': [], 'total_cost': 0, 'total_calls': 0, 'total_tokens': 0},
            'vetting': {'workflows': [], 'total_cost': 0, 'total_calls': 0, 'total_tokens': 0},
            'pitching': {'workflows': [], 'total_cost': 0, 'total_calls': 0, 'total_tokens': 0},
            'enrichment': {'workflows': [], 'total_cost': 0, 'total_calls': 0, 'total_tokens': 0},
            'other': {'workflows': [], 'total_cost': 0, 'total_calls': 0, 'total_tokens': 0}
        }

        workflow_details = []

        # Categorize each workflow log
        for log in workflow_logs:
            workflow_name = log['workflow']
            cost = float(log['cost']) if log['cost'] else 0.0
            calls = log['calls'] if log['calls'] else 0
            tokens = log['total_tokens'] if log['total_tokens'] else 0

            # Create detailed workflow entry
            workflow_entry = {
                'workflow': workflow_name,
                'calls': calls,
                'total_cost': cost,
                'total_tokens': tokens,
                'tokens_in': log.get('tokens_in', 0),
                'tokens_out': log.get('tokens_out', 0),
                'avg_cost_per_call': cost / calls if calls > 0 else 0,
                'avg_execution_time': float(log.get('avg_execution_time_sec', 0))
            }
            workflow_details.append(workflow_entry)

            # Categorize into stage
            categorized = False
            for stage, workflows in workflow_categories.items():
                if workflow_name in workflows:
                    cost_breakdown[stage]['workflows'].append(workflow_entry)
                    cost_breakdown[stage]['total_cost'] += cost
                    cost_breakdown[stage]['total_calls'] += calls
                    cost_breakdown[stage]['total_tokens'] += tokens
                    categorized = True
                    break

            # If not categorized, put in 'other'
            if not categorized:
                cost_breakdown['other']['workflows'].append(workflow_entry)
                cost_breakdown['other']['total_cost'] += cost
                cost_breakdown['other']['total_calls'] += calls
                cost_breakdown['other']['total_tokens'] += tokens

        # Calculate total cost
        total_cost = sum(stage['total_cost'] for stage in cost_breakdown.values())

        # Get unique podcast and pitch counts
        unique_media_logs = await get_ai_usage_logs(
            related_campaign_id=campaign_id,
            start_date=start_date,
            end_date=end_date,
            group_by_column='related_media_id'
        )
        podcast_count = len([m for m in unique_media_logs if m.get('related_media_id') is not None])

        unique_pitch_logs = await get_ai_usage_logs(
            related_campaign_id=campaign_id,
            start_date=start_date,
            end_date=end_date,
            group_by_column='related_pitch_gen_id'
        )
        pitch_count = len([p for p in unique_pitch_logs if p.get('related_pitch_gen_id') is not None])

        # Get actual sent pitch count and placement counts from database
        from podcast_outreach.database.connection import get_db_pool
        sent_pitch_count = 0
        placement_count = 0
        response_count = 0

        try:
            pool = await get_db_pool()
            async with pool.acquire() as conn:
                # Count pitches that were actually sent for this campaign
                pitch_query = """
                SELECT COUNT(*) as sent_count
                FROM pitches
                WHERE campaign_id = $1
                  AND send_ts IS NOT NULL
                """

                # Count placements (responses/bookings) for this campaign
                placement_query = """
                SELECT COUNT(*) as placement_count
                FROM placements
                WHERE campaign_id = $1
                """

                # Count TRUE discoveries from campaign_media_discoveries table
                discovery_query = """
                SELECT COUNT(DISTINCT media_id) as discovery_count
                FROM campaign_media_discoveries
                WHERE campaign_id = $1
                """

                # Build query parameters based on date filters
                if start_date:
                    pitch_query += " AND send_ts >= $2"
                    placement_query += " AND created_at >= $2"
                    discovery_query += " AND discovered_at >= $2"
                    if end_date:
                        pitch_query += " AND send_ts < $3"
                        placement_query += " AND created_at < $3"
                        discovery_query += " AND discovered_at < $3"
                        pitch_result = await conn.fetchrow(pitch_query, campaign_id, start_date, end_date + timedelta(days=1))
                        placement_result = await conn.fetchrow(placement_query, campaign_id, start_date, end_date + timedelta(days=1))
                        discovery_result = await conn.fetchrow(discovery_query, campaign_id, start_date, end_date + timedelta(days=1))
                    else:
                        pitch_result = await conn.fetchrow(pitch_query, campaign_id, start_date)
                        placement_result = await conn.fetchrow(placement_query, campaign_id, start_date)
                        discovery_result = await conn.fetchrow(discovery_query, campaign_id, start_date)
                elif end_date:
                    pitch_query += " AND send_ts < $2"
                    placement_query += " AND created_at < $2"
                    discovery_query += " AND discovered_at < $2"
                    pitch_result = await conn.fetchrow(pitch_query, campaign_id, end_date + timedelta(days=1))
                    placement_result = await conn.fetchrow(placement_query, campaign_id, end_date + timedelta(days=1))
                    discovery_result = await conn.fetchrow(discovery_query, campaign_id, end_date + timedelta(days=1))
                else:
                    pitch_result = await conn.fetchrow(pitch_query, campaign_id)
                    placement_result = await conn.fetchrow(placement_query, campaign_id)
                    discovery_result = await conn.fetchrow(discovery_query, campaign_id)

                sent_pitch_count = pitch_result['sent_count'] if pitch_result else 0
                placement_count = placement_result['placement_count'] if placement_result else 0
                true_discovery_count = discovery_result['discovery_count'] if discovery_result else 0

                # For now, treat placement_count as response_count
                # (Any placement means they responded positively)
                response_count = placement_count

        except Exception as e:
            logger.warning(f"Could not fetch pitch/placement/discovery counts: {e}")
            sent_pitch_count = 0
            placement_count = 0
            response_count = 0
            true_discovery_count = 0

        # Calculate per-media end-to-end cost (for podcasts that were pitched)
        # Get cost per media_id for those with pitches
        per_media_costs = []
        if podcast_count > 0:
            media_cost_logs = await get_ai_usage_logs(
                related_campaign_id=campaign_id,
                start_date=start_date,
                end_date=end_date,
                group_by_column='related_media_id'
            )
            # Filter to only media with pitch activity
            media_with_pitches = [m for m in media_cost_logs if m.get('related_media_id') is not None and float(m.get('cost', 0)) > 0]
            if media_with_pitches:
                per_media_costs = [float(m['cost']) for m in media_with_pitches]

        avg_cost_per_media_e2e = sum(per_media_costs) / len(per_media_costs) if per_media_costs else 0

        # Calculate funnel metrics
        funnel_metrics = {
            'podcasts_discovered': true_discovery_count,  # From campaign_media_discoveries
            'podcasts_with_ai_activity': podcast_count,    # From ai_usage_logs
            'pitches_sent': sent_pitch_count,
            'responses_received': response_count,
            'placements_confirmed': placement_count
        }

        # Calculate funnel-adjusted costs (TRUE cost per outcome)
        funnel_adjusted_costs = {
            'avg_cost_per_response': total_cost / response_count if response_count > 0 else 0,
            'avg_cost_per_placement': total_cost / placement_count if placement_count > 0 else 0
        }

        # Calculate pitch generation count from pitching workflows
        # (pitch_count from related_pitch_gen_id may be 0 if not properly linked)
        pitching_call_count = cost_breakdown['pitching']['total_calls']
        effective_pitch_count = pitching_call_count if pitching_call_count > 0 else pitch_count

        # Calculate metrics
        metrics = {
            'unique_podcasts_processed': podcast_count,
            'pitches_generated': effective_pitch_count,
            'pitches_sent': sent_pitch_count,
            'responses_received': response_count,
            'placements_confirmed': placement_count,
            'avg_cost_per_podcast': total_cost / podcast_count if podcast_count > 0 else 0,
            'avg_cost_per_pitch_generation_only': cost_breakdown['pitching']['total_cost'] / effective_pitch_count if effective_pitch_count > 0 else 0,
            'avg_cost_per_pitch_end_to_end': total_cost / sent_pitch_count if sent_pitch_count > 0 else 0,
            'avg_cost_per_sent_pitch': total_cost / sent_pitch_count if sent_pitch_count > 0 else 0,
            'avg_cost_per_media_end_to_end': avg_cost_per_media_e2e,
            'total_ai_calls': sum(stage['total_calls'] for stage in cost_breakdown.values()),
            'total_tokens_used': sum(stage['total_tokens'] for stage in cost_breakdown.values()),
            'funnel_metrics': funnel_metrics,
            'funnel_adjusted_costs': funnel_adjusted_costs
        }

        return {
            'campaign_id': str(campaign_id),
            'total_ai_cost': round(total_cost, 6),
            'cost_breakdown': {
                stage: {
                    'total_cost': round(data['total_cost'], 6),
                    'total_calls': data['total_calls'],
                    'total_tokens': data['total_tokens'],
                    'workflows': data['workflows']
                }
                for stage, data in cost_breakdown.items()
            },
            'workflow_details': sorted(workflow_details, key=lambda x: x['total_cost'], reverse=True),
            'metrics': metrics,
            'date_range': {
                'start_date': start_date.isoformat() if start_date else None,
                'end_date': end_date.isoformat() if end_date else None
            }
        }

    except Exception as e:
        logger.exception(f"Error getting campaign cost breakdown for {campaign_id}: {e}")
        return {
            'campaign_id': str(campaign_id),
            'error': str(e),
            'total_ai_cost': 0,
            'cost_breakdown': {},
            'workflow_details': [],
            'metrics': {},
            'date_range': {}
        }


async def get_media_cost_breakdown(
    media_id: int,
    campaign_id: Optional[uuid.UUID] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None
) -> Dict[str, Any]:
    """
    Get AI cost breakdown for a specific podcast/media across all workflows.

    Args:
        media_id: The media/podcast ID to analyze
        campaign_id: Optional filter by specific campaign
        start_date: Optional start date filter
        end_date: Optional end date filter

    Returns:
        Dictionary containing:
        - media_id: The media ID
        - total_ai_cost: Total cost for this media
        - cost_breakdown: Costs grouped by stage (discovery, vetting, pitching, enrichment)
        - campaigns_processed: List of campaigns that processed this media
        - workflow_details: Detailed breakdown by workflow
        - metrics: Key metrics (total calls, tokens, etc.)
    """
    try:
        # Get all AI usage logs for this media
        logs_query_params = {
            'related_media_id': media_id,
            'start_date': start_date,
            'end_date': end_date
        }

        # Add campaign filter if provided
        if campaign_id:
            logs_query_params['related_campaign_id'] = campaign_id

        # Get workflow-level breakdown
        workflow_logs = await get_ai_usage_logs(
            **logs_query_params,
            group_by_column='workflow'
        )

        # Calculate total cost
        total_cost = sum(float(log.get('cost', 0)) for log in workflow_logs)

        # Categorize workflows by stage
        workflow_categories = {
            'discovery': [
                'external_discovery_query_analysis',
                'podcast_description_generation',
                'podcast_info_discovery',
                'keyword_expansion',
                'keyword_refinement_podcast',
                'generate_listennotes_genre_ids',
                'generate_podscan_category_ids',
                'ideal_podcast_generation',
                'ai_description_generation'
            ],
            'vetting': [
                'determine_fit_qualitative',
                'vetting_score',
                'match_scoring',
                'episode_analysis',
                'enhanced_vetting_checklist_generation',
                'enhanced_vetting_scoring',
                'podcast_level_analysis'
            ],
            'pitching': [
                'pitch_generation_body',
                'pitch_generation_subject',
                'pitch_generation',
                'followup_generation'
            ],
            'enrichment': [
                'host_name_enrichment',
                'host_extraction',
                'guest_enrichment',
                'guest_extraction',
                'episode_transcription',
                'podcast_transcript_analysis',
                'episode_embedding',
                'episode_chunk_embedding',
                'podcast_embedding',
                'campaign_embedding',
                'media_kit_generation',
                'media_kit_keywords',
                'media_kit_tagline',
                'media_kit_at_a_glance',
                'media_kit_bio',
                'media_kit_talking_points',
                'media_kit_sample_questions',
                'media_kit_testimonials',
                'media_kit_introduction',
                'media_kit_key_achievements',
                'media_kit_short_bio_from_long',
                'media_kit_summary_bio_from_long'
            ]
        }

        # Build cost breakdown by stage
        cost_breakdown = {
            'discovery': {'total_cost': 0, 'total_calls': 0, 'total_tokens': 0, 'workflows': {}},
            'vetting': {'total_cost': 0, 'total_calls': 0, 'total_tokens': 0, 'workflows': {}},
            'pitching': {'total_cost': 0, 'total_calls': 0, 'total_tokens': 0, 'workflows': {}},
            'enrichment': {'total_cost': 0, 'total_calls': 0, 'total_tokens': 0, 'workflows': {}},
            'other': {'total_cost': 0, 'total_calls': 0, 'total_tokens': 0, 'workflows': {}}
        }

        workflow_details = []

        for log in workflow_logs:
            workflow = log.get('workflow', 'unknown')
            cost = float(log.get('cost', 0))
            calls = int(log.get('calls', 0))
            tokens = int(log.get('total_tokens', 0))

            # Determine stage
            stage = 'other'
            for stage_name, workflows in workflow_categories.items():
                if workflow in workflows:
                    stage = stage_name
                    break

            # Add to stage totals
            cost_breakdown[stage]['total_cost'] += cost
            cost_breakdown[stage]['total_calls'] += calls
            cost_breakdown[stage]['total_tokens'] += tokens
            cost_breakdown[stage]['workflows'][workflow] = {
                'cost': round(cost, 6),
                'calls': calls,
                'tokens': tokens
            }

            # Add to detailed list
            workflow_details.append({
                'workflow': workflow,
                'stage': stage,
                'total_cost': round(cost, 6),
                'call_count': calls,
                'total_tokens': tokens,
                'avg_cost_per_call': round(cost / calls, 6) if calls > 0 else 0
            })

        # Get campaigns that processed this media
        campaign_logs = await get_ai_usage_logs(
            related_media_id=media_id,
            start_date=start_date,
            end_date=end_date,
            group_by_column='related_campaign_id'
        )

        campaigns_processed = []
        for log in campaign_logs:
            camp_id = log.get('related_campaign_id')
            if camp_id:
                campaigns_processed.append({
                    'campaign_id': str(camp_id),
                    'total_cost': round(float(log.get('cost', 0)), 6),
                    'total_calls': int(log.get('calls', 0)),
                    'total_tokens': int(log.get('total_tokens', 0))
                })

        # Calculate metrics
        total_calls = sum(stage['total_calls'] for stage in cost_breakdown.values())
        total_tokens = sum(stage['total_tokens'] for stage in cost_breakdown.values())

        metrics = {
            'total_ai_calls': total_calls,
            'total_tokens_used': total_tokens,
            'avg_cost_per_call': round(total_cost / total_calls, 6) if total_calls > 0 else 0,
            'campaigns_count': len(campaigns_processed)
        }

        return {
            'media_id': media_id,
            'total_ai_cost': round(total_cost, 6),
            'cost_breakdown': {
                stage: {
                    'total_cost': round(data['total_cost'], 6),
                    'total_calls': data['total_calls'],
                    'total_tokens': data['total_tokens'],
                    'workflows': data['workflows']
                }
                for stage, data in cost_breakdown.items() if data['total_cost'] > 0
            },
            'campaigns_processed': sorted(campaigns_processed, key=lambda x: x['total_cost'], reverse=True),
            'workflow_details': sorted(workflow_details, key=lambda x: x['total_cost'], reverse=True),
            'metrics': metrics,
            'filters': {
                'campaign_id': str(campaign_id) if campaign_id else None,
                'start_date': start_date.isoformat() if start_date else None,
                'end_date': end_date.isoformat() if end_date else None
            }
        }

    except Exception as e:
        logger.exception(f"Error getting media cost breakdown for media_id {media_id}: {e}")
        return {
            'error': str(e),
            'media_id': media_id
        }
