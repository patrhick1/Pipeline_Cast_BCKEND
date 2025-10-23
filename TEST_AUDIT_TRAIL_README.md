# Audit Trail Testing Guide

## Overview

The `test_audit_trail.py` script validates that all TIER 1 audit trail implementations are working correctly. It tests that `created_by`, `updated_by`, `approved_by`, and `rejected_by` fields are properly populated with person_id values.

## Prerequisites

1. **Database Access**: Ensure your `.env` file has correct database credentials
2. **Migration Completed**: The audit trail migration must be run first:
   ```bash
   venv/Scripts/python.exe -m podcast_outreach.database.migrations.add_system_users_and_fix_audit_fields
   ```
3. **Virtual Environment**: Activate your virtual environment

## Running the Tests

### Quick Run
```bash
venv/Scripts/python.exe test_audit_trail.py
```

### What the Test Does

The script performs **14 comprehensive tests** across all TIER 1 tables:

#### **CAMPAIGNS (3 tests)**
- ✓ Test 1: Create campaign with User 1 → Verify `created_by`
- ✓ Test 2: Update campaign with User 2 → Verify `updated_by`
- ✓ Test 3: Update campaign keywords → Verify `updated_by`

#### **PITCHES (4 tests)**
- ✓ Test 4: AI-generated pitch → Verify `created_by = -2` (system_ai)
- ✓ Test 5: System-created pitch → Verify `created_by = -1` (system)
- ✓ Test 6: User-created pitch → Verify `created_by = user.person_id`
- ✓ Test 7: Update pitch → Verify `updated_by` and `created_by` preserved

#### **PLACEMENTS (3 tests)**
- ✓ Test 8: User creates placement → Verify `created_by`
- ✓ Test 9: User updates placement → Verify `updated_by`
- ✓ Test 10: Webhook creates placement → Verify `created_by = -1` (system)

#### **MATCH_SUGGESTIONS (4 tests)**
- ✓ Test 11: System creates match → Verify `created_by = -1`
- ✓ Test 12: User approves match → Verify `approved_by`
- ✓ Test 13: User rejects match → Verify `rejected_by`
- ✓ Test 14: User updates match → Verify `updated_by`

## Test Data

The script creates:
- **3 test users**: `test_audit_user_1@test.com` (client), `test_audit_user_2@test.com` (admin), `test_audit_user_3@test.com` (staff)
- **1 test podcast**: `TEST_AUDIT_Podcast`
- **1 test campaign**: `TEST_AUDIT_Campaign`
- **Multiple test pitches, placements, and matches**

All test data is automatically cleaned up after tests complete (success or failure).

## Understanding the Output

### Color-Coded Results
- 🟢 **GREEN [PASS]**: Test passed successfully
- 🔴 **RED [FAIL]**: Test failed - audit field not populated correctly
- 🔵 **BLUE [INFO]**: Informational message

### Example Output
```
======================================================================
TIER 1: CAMPAIGNS - Audit Trail Tests
======================================================================
[PASS] Test 1: Campaign creation: created_by = 123 ✓
[PASS] Test 2: Campaign update: updated_by = 124 ✓
[PASS] Test 2: Campaign update preserves created_by: created_by (unchanged) = 123 ✓
```

### Summary Report
At the end, you'll see:
```
======================================================================
TEST SUMMARY
======================================================================

Total Tests: 14
Passed: 14
Failed: 0
```

## Exit Codes

- **0**: All tests passed ✓
- **1**: One or more tests failed ✗

## Troubleshooting

### Test Fails: "Failed to create test users"
**Cause**: Database connection issue or schema not set up
**Solution**:
1. Check `.env` database credentials
2. Ensure database schema is created
3. Verify network connectivity

### Test Fails: "created_by MISMATCH"
**Cause**: Audit trail implementation not working
**Solution**:
1. Check if migration was run: `add_system_users_and_fix_audit_fields.py`
2. Verify system users exist (person_id = -1, -2)
3. Review the specific query function being tested

### Test Fails: "QuotaExceededError"
**Cause**: Test campaign hit match creation limits
**Solution**:
1. Reset the test user's quota in `client_profiles` table
2. Or delete test data manually and re-run

### Cleanup Fails
**Cause**: Database constraints preventing deletion
**Solution**:
- Manually delete test data:
  ```sql
  DELETE FROM people WHERE email LIKE 'test_audit_user_%@test.com';
  DELETE FROM media WHERE name LIKE 'TEST_AUDIT_%';
  ```

## Validation Checklist

After running tests, verify:

- [ ] All 14 tests pass
- [ ] No error messages in console
- [ ] Exit code is 0
- [ ] Test data is cleaned up (check database)

## Next Steps

Once all tests pass:

1. ✅ **TIER 1 is production-ready**
2. Document any failures in `AUDIT_TRAIL_CHANGES_LOG.md`
3. Proceed to TIER 2 implementation (pitch_generations, review_tasks, media)
4. Run tests again after TIER 2 completion

## Testing in Production

**⚠️ WARNING**: Do NOT run this script in production!

This script creates and deletes database records. Only run in:
- Development environment
- Staging environment
- Test database

For production validation, use monitoring queries instead:
```sql
-- Check if audit fields are being populated
SELECT
  COUNT(*) as total_records,
  COUNT(created_by) as has_created_by,
  COUNT(updated_by) as has_updated_by
FROM campaigns
WHERE created_at > NOW() - INTERVAL '1 day';
```

## Support

If tests fail and you can't resolve:
1. Check `AUDIT_TRAIL_CHANGES_LOG.md` for implementation details
2. Review the specific database query function
3. Check if the API router is passing person_id correctly
4. Verify migration completed successfully

## Test Coverage

| Table | Tests | Status |
|-------|-------|--------|
| campaigns | 3 | ✅ Complete |
| pitches | 4 | ✅ Complete |
| placements | 3 | ✅ Complete |
| match_suggestions | 4 | ✅ Complete |
| **TOTAL** | **14** | **✅ TIER 1 Complete** |

TIER 2 and TIER 3 tests will be added after their implementations are complete.
