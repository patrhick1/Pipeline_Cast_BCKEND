# Audit Trail Implementation Guide

## Summary
This document tracks the implementation of proper audit trail fields across the PodcastGuestLaunch backend. All audit fields (created_by, updated_by, approved_by, etc.) will be populated with person_id from authenticated user sessions.

## System Users Created
- **person_id = 1**: `system@podcastguestlaunch.internal` - System-generated actions (scheduler, automated tasks)
- **person_id = 2**: `system_ai@podcastguestlaunch.internal` - AI-generated content (pitch generator)

## Migration Status
- ✅ **Migration file created**: `add_system_users_and_fix_audit_fields.py`
  - Creates system users (person_id 1, 2)
  - Converts `pitch_templates.created_by` TEXT → INTEGER
  - Converts `pitches.created_by` TEXT → INTEGER
  - Maps 'system' → 1, 'system_ai' → 2, emails → person_id lookup

## Implementation Progress

### Phase 1: Database Queries ✅ IN PROGRESS

#### campaigns.py ✅ PARTIAL
- ✅ `create_campaign_in_db()` - Added `created_by: Optional[int]` parameter
- ✅ `update_campaign()` - Added `updated_by: Optional[int]` parameter
- ⏳ `update_campaign_questionnaire_data()` - Needs `updated_by` parameter
- ⏳ `update_campaign_keywords()` - Needs `updated_by` parameter
- ⏳ `update_campaign_smart_send_settings()` - Needs `updated_by` parameter

####media.py ⏳ PENDING
- `upsert_media_in_db()` - Add `imported_by` (INSERT only), `updated_by` (UPDATE only)
- `update_media_enrichment_data()` - Add `updated_by`
- `update_media_with_confidence_check()` - Add `updated_by`
- `update_media_manual_override()` - Add `updated_by`

#### match_suggestions.py ⏳ PENDING
- `create_match_suggestion_in_db()` - Add `created_by`
- `update_match_suggestion_in_db()` - Add `rejected_by` (when status='rejected')
- `approve_match_and_create_pitch_task()` - Add `approved_by`

#### pitch_generations.py ⏳ PENDING
- `create_pitch_generation_in_db()` - Add `generated_by`
- `update_pitch_generation_in_db()` - Add `updated_by`
- `approve_pitch_generation()` - Replace `reviewer_id` with `approved_by`

#### placements.py ⏳ PENDING
- `create_placement_in_db()` - Add `created_by`
- `update_placement_in_db()` - Add `updated_by`

#### pitches.py ⏳ PENDING
- `create_pitch_in_db()` - Add `created_by` (INTEGER), remove 'system' default

#### review_tasks.py ⏳ PENDING
- `create_review_task_in_db()` - Add `created_by`
- `update_review_task_status_in_db()` - Add `completed_by` (when status='completed')

#### pitch_templates.py ⏳ PENDING
- `create_template()` - Change `created_by` from TEXT to INTEGER

#### admin_global_settings.py ⏳ PENDING
- `update_setting()` - Add `updated_by`
- `update_smart_send_global_schedule()` - Add `updated_by`

### Phase 2: API Routers ⏳ PENDING

Pattern to apply:
```python
person_id = user.get('person_id')
await query_function(..., created_by=person_id)  # for INSERT
await query_function(..., updated_by=person_id)  # for UPDATE
```

#### api/routers/campaigns.py ⏳ PENDING
- `create_campaign_api()` - Pass `created_by=user['person_id']`
- `update_campaign_api()` - Pass `updated_by=user['person_id']`
- `update_campaign_questionnaire()` - Pass `updated_by=user['person_id']`

#### api/routers/admin_matches.py ⏳ PENDING
- Match approval endpoint - Pass `approved_by=user['person_id']`
- Match rejection endpoint - Pass `rejected_by=user['person_id']`

#### api/routers/admin_pitch_generations.py ⏳ PENDING
- Pitch generation creation - Pass `generated_by=user['person_id']`
- Pitch approval endpoint - Pass `approved_by=user['person_id']`

#### api/routers/placements.py ⏳ PENDING
- Placement creation - Pass `created_by=user['person_id']`
- Placement updates - Pass `updated_by=user['person_id']`

#### api/routers/review_tasks.py ⏳ PENDING
- Task completion - Pass `completed_by=user['person_id']`

#### api/routers/admin_media.py ⏳ PENDING
- Media import/creation - Pass `imported_by=user['person_id']`
- Media updates - Pass `updated_by=user['person_id']`

#### api/routers/admin_global_settings.py ⏳ PENDING
- Settings updates - Pass `updated_by=user['person_id']`

#### api/routers/pitch_templates.py ⏳ PENDING
- Template creation - Pass `created_by=user['person_id']`

### Phase 3: Service Layer ⏳ PENDING

#### services/pitches/generator.py ⏳ PENDING
- When calling `create_pitch_generation_in_db()` - Accept and pass `generated_by`
- When calling `create_pitch_in_db()` - Pass `created_by=2` (system_ai) or user person_id

#### services/campaigns/manager.py ⏳ PENDING
- If calls campaign create/update - Accept and pass through `created_by` / `updated_by`

#### services/discovery/match_creator.py ⏳ PENDING
- If calls `create_match_suggestion_in_db()` - Accept and pass `created_by`

#### services/scheduler/ ⏳ PENDING
- Any functions creating pitches/placements should use `created_by=1` (system)

### Phase 4: Testing ⏳ PENDING

For each operation type:

**INSERT Operations:**
- [ ] Campaign creation populates `created_by`
- [ ] Media import populates `imported_by`
- [ ] Match creation populates `created_by`
- [ ] Pitch generation populates `generated_by`
- [ ] Placement creation populates `created_by`
- [ ] Review task creation populates `created_by`

**UPDATE Operations:**
- [ ] Campaign updates populate `updated_by`
- [ ] Media updates populate `updated_by`
- [ ] Pitch generation updates populate `updated_by`
- [ ] Placement updates populate `updated_by`

**SPECIFIC ACTIONS:**
- [ ] Match approval populates `approved_by`
- [ ] Match rejection populates `rejected_by`
- [ ] Pitch approval populates `approved_by`
- [ ] Review task completion populates `completed_by`

**SYSTEM ACTIONS:**
- [ ] Scheduler-generated pitches have `created_by=1`
- [ ] AI-generated pitches have `created_by=2`

## Files Modified

### Completed (3):
1. ✅ `database/migrations/add_system_users_and_fix_audit_fields.py` (NEW)
2. ✅ `database/queries/campaigns.py` (PARTIAL - 2 functions updated)

### Pending (20):
3. ⏳ `database/queries/campaigns.py` (complete remaining functions)
4. ⏳ `database/queries/media.py`
5. ⏳ `database/queries/match_suggestions.py`
6. ⏳ `database/queries/pitch_generations.py`
7. ⏳ `database/queries/placements.py`
8. ⏳ `database/queries/pitches.py`
9. ⏳ `database/queries/review_tasks.py`
10. ⏳ `database/queries/pitch_templates.py`
11. ⏳ `database/queries/admin_global_settings.py`
12. ⏳ `api/routers/campaigns.py`
13. ⏳ `api/routers/admin_matches.py`
14. ⏳ `api/routers/admin_pitch_generations.py`
15. ⏳ `api/routers/placements.py`
16. ⏳ `api/routers/review_tasks.py`
17. ⏳ `api/routers/admin_media.py`
18. ⏳ `api/routers/admin_global_settings.py`
19. ⏳ `api/routers/pitch_templates.py`
20. ⏳ `services/pitches/generator.py`
21. ⏳ `services/campaigns/manager.py`
22. ⏳ `services/discovery/match_creator.py`

## Next Steps

1. **Run Migration**: Execute `add_system_users_and_fix_audit_fields.py` to create system users and convert TEXT fields
2. **Complete campaigns.py**: Finish remaining update functions
3. **Continue with other query files**: Follow the pattern established in campaigns.py
4. **Update API routers**: Extract person_id and pass to queries
5. **Update service layer**: Pass through person_id where needed
6. **Test thoroughly**: Verify each operation type populates correct audit fields

## Notes

- All audit fields are OPTIONAL (can be NULL) to handle edge cases
- System-generated actions use person_id 1 or 2
- Migration includes rollback functionality if needed
- Created_by is set ONCE on INSERT, never updated
- Updated_by is set on every UPDATE operation
- Specific action fields (approved_by, rejected_by, completed_by) are set only when that action occurs
