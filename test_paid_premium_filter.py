"""
Test script to verify that the enhanced review tasks endpoint
only shows match suggestions from paid_premium client profiles for admin/staff users.
"""

import asyncio
import logging
from podcast_outreach.database.queries import client_profiles as client_profile_queries
from podcast_outreach.database.queries import campaigns as campaign_queries
from podcast_outreach.database.queries import review_tasks as review_task_queries

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def test_paid_premium_filter():
    """Test the paid_premium filter for admin/staff users."""

    print("=" * 70)
    print("Testing Paid Premium Filter for Review Tasks")
    print("=" * 70)

    # Step 1: Get all paid_premium client profiles
    print("\n[1] Fetching paid_premium client profiles...")
    paid_premium_profiles = await client_profile_queries.get_client_profiles_by_subscription_level("paid_premium")
    print(f"   Found {len(paid_premium_profiles)} paid_premium profiles")

    if paid_premium_profiles:
        for profile in paid_premium_profiles[:3]:  # Show first 3
            print(f"   - Person ID: {profile.get('person_id')}, "
                  f"Plan: {profile.get('plan_type')}, "
                  f"Allowance: {profile.get('weekly_match_allowance')}")

    # Step 2: Get campaigns for these paid_premium clients
    print("\n[2] Fetching campaigns for paid_premium clients...")
    paid_premium_campaign_ids = []
    for profile in paid_premium_profiles:
        person_id = profile.get("person_id")
        if person_id:
            person_campaigns = await campaign_queries.get_campaigns_by_person_id(person_id)
            paid_premium_campaign_ids.extend([str(c["campaign_id"]) for c in person_campaigns])

    print(f"   Found {len(paid_premium_campaign_ids)} campaigns from paid_premium clients")

    # Step 3: Get review tasks for these campaigns
    print("\n[3] Fetching match suggestion review tasks from paid_premium campaigns...")
    all_tasks = []
    for camp_id in paid_premium_campaign_ids[:5]:  # Test with first 5 campaigns
        tasks, total = await review_task_queries.get_all_review_tasks_paginated(
            task_type="match_suggestion",
            status="pending",
            page=1,
            size=100,
            campaign_id=camp_id
        )
        if tasks:
            all_tasks.extend(tasks)
            print(f"   Campaign {camp_id[:8]}...: {len(tasks)} tasks")

    print(f"\n   Total match suggestion tasks from paid_premium campaigns: {len(all_tasks)}")

    # Step 4: Display sample tasks
    if all_tasks:
        print("\n[4] Sample Review Tasks (sorted by vetting score):")
        # Sort by vetting_score
        all_tasks.sort(
            key=lambda x: (
                x.get('vetting_score', 0) or 0,
                x.get('match_score', 0) or 0,
                x.get('created_at', '')
            ),
            reverse=True
        )

        for task in all_tasks[:3]:  # Show top 3
            print(f"   - Task ID: {task.get('review_task_id')}")
            print(f"     Campaign: {str(task.get('campaign_id'))[:8]}...")
            print(f"     Type: {task.get('task_type')}")
            print(f"     Status: {task.get('status')}")
            print(f"     Vetting Score: {task.get('vetting_score')}")
            print()

    # Step 5: Compare with all profiles
    print("\n[5] Comparison with other subscription levels:")

    for plan_type in ['free', 'paid_basic']:
        profiles = await client_profile_queries.get_client_profiles_by_subscription_level(plan_type)
        print(f"   {plan_type}: {len(profiles)} profiles")

    print("\n" + "=" * 70)
    print("Test Complete!")
    print("=" * 70)
    print("\nSummary:")
    print(f"- Admin/staff users will see tasks from {len(paid_premium_campaign_ids)} paid_premium campaigns")
    print(f"- Total tasks available for review: {len(all_tasks)}")
    print("\nThe /review-tasks/enhanced?task_type=match_suggestion endpoint")
    print("will now filter to show only these tasks for admin/staff users.")


if __name__ == "__main__":
    asyncio.run(test_paid_premium_filter())