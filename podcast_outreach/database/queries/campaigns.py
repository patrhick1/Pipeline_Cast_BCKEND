"""Campaign related database queries."""
from typing import Dict, Any, Optional, List, Tuple
import uuid
import json
from datetime import date, datetime, timezone # Ensure timezone is imported

from podcast_outreach.logging_config import get_logger
from podcast_outreach.database.connection import get_db_pool, get_background_task_pool
import asyncpg

logger = get_logger(__name__)

def _process_campaign_row(row: dict, campaign_id: Optional[uuid.UUID] = None) -> dict:
    """Helper function to process campaign row data, handling JSONB deserialization."""
    processed_row = dict(row)
    
    # Handle JSONB fields deserialization
    jsonb_fields = ['questionnaire_responses', 'auto_discovery_progress']
    for field in jsonb_fields:
        if field in processed_row:
            value = processed_row[field]
            # asyncpg should return JSONB as dict/list, but handle edge cases
            if isinstance(value, str):
                # Handle string representation of JSON
                if value == '{}':
                    processed_row[field] = {}
                elif value == '[]':
                    processed_row[field] = []
                elif value in ('null', 'NULL', None):
                    processed_row[field] = None
                else:
                    try:
                        processed_row[field] = json.loads(value)
                    except json.JSONDecodeError as e:
                        logger.error(f"Failed to parse {field} for campaign {campaign_id or 'unknown'}: {e}. Setting to empty dict.")
                        processed_row[field] = {} if field == 'auto_discovery_progress' else None
            elif value is None:
                # Set default for auto_discovery_progress if None
                if field == 'auto_discovery_progress':
                    processed_row[field] = {}
            # If it's already a dict/list, leave it as is
    
    # Handle embedding conversion
    if processed_row.get('embedding') and isinstance(processed_row['embedding'], str):
        try:
            import numpy as np
            # PostgreSQL returns vectors as strings like '[0.1, 0.2, ...]'
            processed_row['embedding'] = np.array(eval(processed_row['embedding']))
        except:
            try:
                processed_row['embedding'] = np.array(json.loads(processed_row['embedding']))
            except:
                logger.warning(f"Could not parse embedding for campaign {campaign_id or 'unknown'}")
                processed_row['embedding'] = None
    
    return processed_row

async def create_campaign_in_db(campaign_data: Dict[str, Any], created_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
    query = """
    INSERT INTO campaigns (
        campaign_id, person_id, attio_client_id, campaign_name, campaign_type,
        campaign_bio, campaign_angles, campaign_keywords, questionnaire_keywords,
        gdoc_keywords, compiled_social_posts, podcast_transcript_content,
        compiled_articles_content, mock_interview_transcript, start_date, end_date,
        goal_note, media_kit_content, instantly_campaign_id, ideal_podcast_description,
        questionnaire_responses, created_by
    ) VALUES (
        $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16,
        $17, $18, $19, $20, $21, $22
    ) RETURNING *;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            keywords = campaign_data.get("campaign_keywords", []) or []
            
            q_responses_dict = campaign_data.get('questionnaire_responses')
            
            # --- SOLUTION: Explicitly serialize the dictionary to a JSON string ---
            q_responses_json_str = None
            if isinstance(q_responses_dict, dict):
                q_responses_json_str = json.dumps(q_responses_dict)
            elif q_responses_dict is None:
                q_responses_json_str = None # Or 'null'::jsonb if your DB requires it for NULLs
            else:
                # If it's already a string, assume it's valid JSON or handle error
                # For safety, if it's not a dict or None, log a warning and set to None
                logger.warning(f"questionnaire_responses for campaign {campaign_data.get('campaign_id')} is not a dict or None, type: {type(q_responses_dict)}. Setting to NULL for DB.")
                q_responses_json_str = None

            row = await conn.fetchrow(
                query,
                campaign_data['campaign_id'],
                campaign_data['person_id'],
                campaign_data.get('attio_client_id'),
                campaign_data['campaign_name'],
                campaign_data.get('campaign_type'),
                campaign_data.get('campaign_bio'),
                campaign_data.get('campaign_angles'),
                keywords,
                campaign_data.get('questionnaire_keywords', []) or [],
                campaign_data.get('gdoc_keywords', []) or [],
                campaign_data.get('compiled_social_posts'),
                campaign_data.get('podcast_transcript_content'),
                campaign_data.get('compiled_articles_content'),
                campaign_data.get('mock_interview_transcript'),
                campaign_data.get('start_date'),
                campaign_data.get('end_date'),
                campaign_data.get('goal_note'),
                campaign_data.get('media_kit_content'),
                campaign_data.get('instantly_campaign_id'),
                campaign_data.get('ideal_podcast_description'),
                q_responses_json_str,
                created_by  # Audit trail: who created this campaign
            )
            logger.info(f"Campaign created: {campaign_data.get('campaign_id')}")
            return dict(row) if row else None
        except Exception as e:
            logger.exception(f"Error creating campaign (ID: {campaign_data.get('campaign_id')}) in DB: {e}")
            raise

async def get_campaigns_by_ids(campaign_ids: List[uuid.UUID]) -> Dict[uuid.UUID, Dict[str, Any]]:
    """Batch fetch campaigns by multiple IDs for performance optimization."""
    if not campaign_ids:
        return {}

    # Convert UUIDs to strings for the query
    campaign_id_strs = [str(cid) for cid in campaign_ids]

    query = """
    SELECT c.*, p.full_name AS client_name
    FROM campaigns c
    LEFT JOIN people p ON c.person_id = p.person_id
    WHERE c.campaign_id = ANY($1::uuid[])
    """

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, campaign_id_strs)
            result = {}
            for row in rows:
                processed_row = _process_campaign_row(row, row['campaign_id'])
                result[processed_row['campaign_id']] = processed_row
            return result
        except Exception as e:
            logger.error(f"Error batch fetching campaigns: {e}")
            return {}

async def get_campaign_by_id(campaign_id: uuid.UUID, pool: Optional[asyncpg.Pool] = None) -> Optional[Dict[str, Any]]:
    query = """
    SELECT c.*, p.full_name AS client_name
    FROM campaigns c
    LEFT JOIN people p ON c.person_id = p.person_id
    WHERE c.campaign_id = $1;
    """
    if pool is None:
        pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, campaign_id)
            if not row:
                logger.warning(f"Campaign not found: {campaign_id}")
                return None

            return _process_campaign_row(row, campaign_id)
        except Exception as e:
            logger.exception(f"Error fetching campaign {campaign_id}: {e}")
            raise

async def get_campaigns_by_person_id(person_id: int, limit: int = 1000) -> List[Dict[str, Any]]:
    """Get campaigns for a specific person with a safety limit."""
    query = """
    SELECT * FROM campaigns 
    WHERE person_id = $1
    ORDER BY created_at DESC
    LIMIT $2;
    """
    
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, person_id, limit)
            return [_process_campaign_row(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching campaigns for person {person_id}: {e}")
            return []

async def get_all_campaigns_from_db(
    skip: int = 0, 
    limit: int = 100,
    person_id: Optional[int] = None # New parameter
) -> List[Dict[str, Any]]:
    """Fetches campaigns with pagination, optionally filtered by person_id."""
    params = [skip, limit]
    where_clauses = []
    
    param_idx = 3 # Start after skip and limit
    if person_id is not None:
        where_clauses.append(f"person_id = ${param_idx}")
        params.append(person_id)
        param_idx +=1

    where_sql = ""
    if where_clauses:
        where_sql = "WHERE " + " AND ".join(where_clauses)
    
    # Note: Parameter order for LIMIT and OFFSET is $1, $2 in the final query if no WHERE. 
    # If WHERE exists, they shift. It's safer to build params list carefully.
    # Corrected approach: query parameters for WHERE first, then pagination.
    
    final_params = []
    final_where_clauses = []
    current_param_idx = 1

    if person_id is not None:
        final_where_clauses.append(f"person_id = ${current_param_idx}")
        final_params.append(person_id)
        current_param_idx += 1
    
    final_where_sql = ""
    if final_where_clauses:
        final_where_sql = "WHERE " + " AND ".join(final_where_clauses)

    final_params.extend([limit, skip]) # limit is $N, offset is $N+1
    limit_param_num = current_param_idx
    offset_param_num = current_param_idx + 1

    query = f"""SELECT * FROM campaigns 
                 {final_where_sql} 
                 ORDER BY created_at DESC 
                 LIMIT ${limit_param_num} OFFSET ${offset_param_num};"""
    
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, *final_params)
            # Use the helper function to process rows
            return [_process_campaign_row(row) for row in rows]
        except Exception as e:
            logger.exception(f"Error fetching campaigns (person_id: {person_id}): {e}")
            # Consider re-raising or returning empty list based on desired error handling
            raise

async def update_campaign(campaign_id: uuid.UUID, update_fields: Dict[str, Any], updated_by: Optional[int] = None, pool: Optional[asyncpg.Pool] = None) -> Optional[Dict[str, Any]]:
    if not update_fields:
        logger.warning(f"No update data for campaign {campaign_id}. Fetching current.")
        return await get_campaign_by_id(campaign_id)

    # Add updated_by to update_fields if provided
    if updated_by is not None:
        update_fields = {**update_fields, 'updated_by': updated_by}

    set_clauses = []
    values = []
    idx = 1
    for key, val in update_fields.items():
        if key == "campaign_keywords" and val is not None and not isinstance(val, list):
            keywords_list = [kw.strip() for kw in str(val).split(',') if kw.strip()]
            if not keywords_list and str(val).strip():
                keywords_list = [kw.strip() for kw in str(val).split() if kw.strip()]
            val = keywords_list
        
        if key == "questionnaire_keywords" and val is not None and not isinstance(val, list):
            # Similar handling for questionnaire_keywords if it can come as a string
            q_keywords_list = [kw.strip() for kw in str(val).split(',') if kw.strip()]
            if not q_keywords_list and str(val).strip():
                q_keywords_list = [kw.strip() for kw in str(val).split() if kw.strip()]
            val = q_keywords_list
        
        if key == "gdoc_keywords" and val is not None and not isinstance(val, list):
            # Similar handling for gdoc_keywords if it can come as a string
            gdoc_keywords_list = [kw.strip() for kw in str(val).split(',') if kw.strip()]
            if not gdoc_keywords_list and str(val).strip():
                gdoc_keywords_list = [kw.strip() for kw in str(val).split() if kw.strip()]
            val = gdoc_keywords_list

        if key == "embedding" and isinstance(val, list):
            # Convert list of floats to pgvector-compatible string format '[f1,f2,...]'
            val = str(val).replace(" ", "") # Ensure no spaces, pgvector is sensitive

        # Handle JSONB fields that need serialization
        jsonb_fields = {'questionnaire_responses', 'auto_discovery_progress'}
        
        if key in jsonb_fields:
            if isinstance(val, dict):
                val = json.dumps(val) # Serialize to JSON string for update
            elif isinstance(val, list):
                val = json.dumps(val) # Also handle lists
            elif val is None:
                pass # Keep as None
            else:
                # If it's already a string, assume it's valid JSON
                if not isinstance(val, str):
                    logger.warning(f"Updating {key} for campaign {campaign_id} with non-dict/non-list/non-None value of type {type(val)}. This might cause issues if not a valid JSON string.")

        set_clauses.append(f"{key} = ${idx}")
        values.append(val)
        idx += 1

    if not set_clauses:
        return await get_campaign_by_id(campaign_id)

    set_clause_str = ", ".join(set_clauses)
    query = f"UPDATE campaigns SET {set_clause_str} WHERE campaign_id = ${idx} RETURNING *;"
    values.append(campaign_id)

    if pool is None:
        pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(query, *values)
            if not row:
                logger.warning(f"Campaign {campaign_id} not found after update or update returned no rows.")
                return None
            
            processed_row = _process_campaign_row(row, campaign_id)
            logger.info(f"Campaign updated: {campaign_id} with fields: {list(update_fields.keys())}")
            return processed_row

        except Exception as e:
            logger.exception(f"Error updating campaign {campaign_id}: {e}")
            raise

            logger.exception(f"Error updating campaign keywords: {e}")
            raise

async def create_temporary_discovery_campaign(keywords: List[str]) -> Optional[uuid.UUID]:
    """Creates a temporary, dummy campaign to be used for a single discovery session."""
    campaign_id = uuid.uuid4()
    campaign_name = f"temp-discovery-{campaign_id}"
    # A dummy person_id is required due to foreign key constraints.
    # In a real application, this might point to a generic system user.
    dummy_person_id = 1 # Assuming a person with ID 1 exists.

    query = """
    INSERT INTO campaigns (campaign_id, person_id, campaign_name, campaign_keywords, auto_discovery_enabled)
    VALUES ($1, $2, $3, $4, FALSE)
    RETURNING campaign_id;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            result = await conn.fetchval(query, campaign_id, dummy_person_id, campaign_name, keywords)
            logger.info(f"Created temporary discovery campaign {result} with {len(keywords)} keywords.")
            return result
        except Exception as e:
            logger.error(f"Failed to create temporary discovery campaign: {e}")
            return None

async def delete_campaign_from_db(campaign_id: uuid.UUID) -> bool:
    query = "DELETE FROM campaigns WHERE campaign_id = $1;"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            result = await conn.execute(query, campaign_id)
            deleted_count = int(result.split(" ")[1]) if result.startswith("DELETE ") else 0
            if deleted_count > 0:
                logger.info(f"Campaign deleted: {campaign_id}")
                return True
            logger.warning(f"Campaign not found for deletion or delete failed: {campaign_id}")
            return False
        except Exception as e:
            logger.exception(f"Error deleting campaign {campaign_id} from DB: {e}")
            raise

async def count_active_campaigns(person_id: Optional[int] = None, plan_type: Optional[str] = None) -> int:
    """Counts active campaigns. An active campaign has no end_date or end_date is in the future."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            today = date.today()
            base_query = "SELECT COUNT(*) FROM campaigns c"
            params = [today]
            conditions = ["(c.end_date IS NULL OR c.end_date >= $1)"]

            if person_id is not None:
                conditions.append(f"c.person_id = ${len(params) + 1}")
                params.append(person_id)

            if plan_type is not None:
                base_query += " JOIN client_profiles cp ON c.person_id = cp.person_id"
                conditions.append(f"cp.plan_type = ${len(params) + 1}")
                params.append(plan_type)

            base_query += " WHERE " + " AND ".join(conditions)

            count = await conn.fetchval(base_query, *params)
            return count if count is not None else 0
        except Exception as e:
            logger.exception(f"Error counting active campaigns (person_id: {person_id}, plan_type: {plan_type}): {e}")
            return 0

async def get_campaigns_with_embeddings(limit: int = 200, offset: int = 0, person_id: Optional[int] = None) -> Tuple[List[Dict[str, Any]], int]:
    """
    Fetches campaigns that have an embedding, ordered by creation date, optionally filtered by person_id.
    Returns a list of campaign records and the total count of such campaigns.
    """
    base_query = "FROM campaigns WHERE embedding IS NOT NULL"
    count_base_query = "SELECT COUNT(*) FROM campaigns WHERE embedding IS NOT NULL"
    
    params = []
    conditions = []
    param_idx = 1

    if person_id is not None:
        conditions.append(f"person_id = ${param_idx}")
        params.append(person_id)
        param_idx += 1
    
    where_clause = ""
    if conditions:
        where_clause = " AND " + " AND ".join(conditions) # Add to existing WHERE embedding IS NOT NULL

    query_sql = f"SELECT * {base_query} {where_clause} ORDER BY created_at DESC LIMIT ${param_idx} OFFSET ${param_idx + 1};"
    count_sql = f"{count_base_query} {where_clause};"
    
    final_query_params = params + [limit, offset]
    final_count_params = params

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query_sql, *final_query_params)
            total_count_record = await conn.fetchrow(count_sql, *final_count_params)
            total = total_count_record['count'] if total_count_record else 0
            return [_process_campaign_row(row) for row in rows], total
        except Exception as e:
            logger.error(f"Error fetching campaigns with embeddings (person_id: {person_id}): {e}", exc_info=True)
            return [], 0

async def update_campaign_status(campaign_id: uuid.UUID, status: str, status_message: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """
    Updates the status of a campaign. Assumes 'status' and 'status_message' columns exist or are handled by other means.
    This is a placeholder; actual implementation depends on how campaign status is stored.
    If campaigns table has 'campaign_status' and 'status_notes' fields, it would be:
    """
    # Example: UPDATE campaigns SET campaign_status = $1, status_notes = $2, updated_at = NOW() 
    #          WHERE campaign_id = $3 RETURNING *;
    logger.info(f"Attempting to update status for campaign {campaign_id} to '{status}' with message: '{status_message}'. This function is a placeholder.")
    # For now, just fetch and return the campaign as no actual status fields are defined for update here.
    return await get_campaign_by_id(campaign_id)

async def update_campaign_questionnaire_data(campaign_id: str, questionnaire_data: Dict[str, Any],
                                           mock_interview_transcript: str, questionnaire_keywords: List[str],
                                           ideal_podcast_description: str, updated_by: Optional[int] = None) -> bool:
    """Update campaign with questionnaire/chatbot data"""
    query = """
    UPDATE campaigns
    SET questionnaire_responses = $1,
        mock_interview_transcript = $2,
        questionnaire_keywords = $3,
        ideal_podcast_description = $4,
        campaign_keywords = COALESCE(campaign_keywords, '{}') || $3,
        updated_by = $6
    WHERE campaign_id = $5
    RETURNING campaign_id;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # Convert questionnaire_data to JSON string
            questionnaire_json = json.dumps(questionnaire_data) if isinstance(questionnaire_data, dict) else questionnaire_data
            
            row = await conn.fetchrow(
                query,
                questionnaire_json,
                mock_interview_transcript,
                questionnaire_keywords,
                ideal_podcast_description,
                uuid.UUID(campaign_id),
                updated_by  # Audit trail: who updated questionnaire data
            )
            
            if row:
                logger.info(f"Updated questionnaire data for campaign {campaign_id}")
                return True
            return False
        except Exception as e:
            logger.exception(f"Error updating campaign questionnaire data: {e}")
            raise

async def update_campaign_keywords(campaign_id: str, keywords: List[str], updated_by: Optional[int] = None) -> bool:
    """Update campaign keywords (auto-save from chatbot)"""
    query = """
    UPDATE campaigns
    SET campaign_keywords = COALESCE(campaign_keywords, '{}') || $1
    WHERE campaign_id = $2
    RETURNING campaign_id;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            # Remove duplicates while preserving order
            existing = await conn.fetchval(
                "SELECT campaign_keywords FROM campaigns WHERE campaign_id = $1",
                uuid.UUID(campaign_id)
            )

            if existing:
                all_keywords = list(existing) + keywords
                unique_keywords = list(dict.fromkeys(all_keywords))  # Remove duplicates
            else:
                unique_keywords = keywords

            # Update with unique keywords
            update_query = """
            UPDATE campaigns
            SET campaign_keywords = $1,
                updated_by = $3
            WHERE campaign_id = $2
            RETURNING campaign_id;
            """

            row = await conn.fetchrow(update_query, unique_keywords, uuid.UUID(campaign_id), updated_by)
            
            if row:
                logger.info(f"Updated keywords for campaign {campaign_id}: {len(unique_keywords)} total")
                return True
            return False
        except Exception as e:
            logger.exception(f"Error updating campaign keywords: {e}")
            raise

async def update_campaign_smart_send_settings(campaign_id: uuid.UUID, settings: Dict[str, Any], updated_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """Updates the smart send settings for a specific campaign."""
    query = """
    UPDATE campaigns
    SET smart_send_enabled = $1,
        smart_send_days = $2,
        smart_send_start_time = $3,
        smart_send_end_time = $4,
        updated_by = $6
    WHERE campaign_id = $5
    RETURNING *;
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(
                query,
                settings['enabled'],
                settings['days'],
                settings['start_time'],
                settings['end_time'],
                campaign_id,
                updated_by  # Audit trail: who updated smart send settings
            )
            if row:
                logger.info(f"Updated Smart Send settings for campaign {campaign_id}")
                return _process_campaign_row(row, campaign_id)
            return None
        except Exception as e:
            logger.exception(f"Error updating Smart Send settings for campaign {campaign_id}: {e}")
            raise

async def get_campaigns_with_subscriptions() -> List[Dict[str, Any]]:
    """
    Fetches all campaigns with enriched subscription information.
    Returns campaign details along with client email, name, and subscription plan.
    """
    query = """
    SELECT
        c.campaign_id,
        c.campaign_name,
        c.person_id,
        p.email AS client_email,
        p.full_name AS client_name,
        COALESCE(cp.plan_type, 'free') AS subscription_plan
    FROM campaigns c
    INNER JOIN people p ON c.person_id = p.person_id
    LEFT JOIN client_profiles cp ON p.person_id = cp.person_id
    ORDER BY c.created_at DESC;
    """

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query)
            result = [dict(row) for row in rows]
            logger.info(f"Fetched {len(result)} campaigns with subscription information")
            return result
        except Exception as e:
            logger.exception(f"Error fetching campaigns with subscriptions: {e}")
            raise

async def get_campaign_grant_ids(campaign_id: uuid.UUID) -> List[str]:
    """
    Get all active Nylas grant IDs for a campaign from campaign_email_accounts table.

    Returns list of grant_ids, with primary account first if available.
    Returns empty list if no active Nylas accounts configured.
    """
    query = """
    SELECT nylas_grant_id
    FROM campaign_email_accounts
    WHERE campaign_id = $1
    AND is_active = true
    AND nylas_grant_id IS NOT NULL
    ORDER BY is_primary DESC, last_used_at ASC NULLS LAST
    """

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        try:
            rows = await conn.fetch(query, campaign_id)
            grant_ids = [row['nylas_grant_id'] for row in rows]
            logger.debug(f"Found {len(grant_ids)} active grant IDs for campaign {campaign_id}")
            return grant_ids
        except Exception as e:
            logger.exception(f"Error fetching grant IDs for campaign {campaign_id}: {e}")
            return []

async def get_primary_campaign_grant_id(campaign_id: uuid.UUID) -> Optional[str]:
    """
    Get the primary (or first available) Nylas grant ID for a campaign.

    Priority:
    1. Primary account (is_primary=true)
    2. Least recently used active account
    3. None if no active accounts
    """
    grant_ids = await get_campaign_grant_ids(campaign_id)
    return grant_ids[0] if grant_ids else None
