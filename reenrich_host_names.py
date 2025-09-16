#!/usr/bin/env python3
"""
Script to re-enrich host names for discoveries blocked from vetting.
This uses the improved HostNameEnricher service with structured AI output.
"""

import asyncio
import os
import sys
from dotenv import load_dotenv
from datetime import datetime, timezone

# Add project root to path
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '.'))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

load_dotenv()

# Import necessary services
from podcast_outreach.services.enrichment.host_name_enricher import HostNameEnricher
from podcast_outreach.database.connection import get_db_pool, init_db_pool, close_db_pool

async def verify_improvements():
    """
    Check how many discoveries are now ready for vetting.
    """
    pool = await get_db_pool()

    print("\n" + "=" * 80)
    print("VERIFICATION - CHECKING IMPROVEMENTS")
    print("=" * 80)

    # Check new statistics
    query_stats = """
    SELECT
        COUNT(*) as total,
        COUNT(*) FILTER (WHERE m.host_names IS NOT NULL
                         AND array_length(m.host_names, 1) > 0
                         AND m.host_names_confidence >= 0.8) as ready_for_vetting,
        COUNT(*) FILTER (WHERE m.host_names IS NULL) as no_host_names,
        COUNT(*) FILTER (WHERE m.host_names IS NOT NULL
                         AND array_length(m.host_names, 1) > 0
                         AND (m.host_names_confidence IS NULL OR m.host_names_confidence < 0.8)) as low_confidence
    FROM campaign_media_discoveries cmd
    JOIN media m ON cmd.media_id = m.media_id
    WHERE cmd.enrichment_status = 'completed'
    AND cmd.vetting_status = 'pending'
    """

    async with pool.acquire() as conn:
        result = await conn.fetchrow(query_stats)

        total = result['total']
        ready = result['ready_for_vetting']
        no_hosts = result['no_host_names']
        low_conf = result['low_confidence']

        print(f"Total pending vetting: {total}")
        print(f"Ready for vetting (confidence >= 0.8): {ready} ({ready/total*100:.1f}%)" if total > 0 else "Ready for vetting: 0")
        print(f"Still missing host names: {no_hosts} ({no_hosts/total*100:.1f}%)" if total > 0 else "Still missing host names: 0")
        print(f"Low confidence (< 0.8): {low_conf} ({low_conf/total*100:.1f}%)" if total > 0 else "Low confidence: 0")

        print(f"\n[COMPLETE] {ready} discoveries are ready for vetting!")

async def main(fix_confidence: bool = False, limit: int = 50):
    """Main execution function."""
    try:
        # Initialize database pool
        await init_db_pool()

        # Initialize the enricher
        enricher = HostNameEnricher()

        # Step 1: Fix existing confidence scores if requested
        if fix_confidence:
            print("\n" + "=" * 80)
            print("FIXING CONFIDENCE SCORES FOR EXISTING HOST NAMES")
            print("=" * 80)

            results = await enricher.fix_existing_confidence_scores(limit=100)
            print(f"Fixed confidence scores for {results['fixed']} media items")

        # Step 2: Re-enrich media without host names
        print("\n" + "=" * 80)
        print("RE-ENRICHING MEDIA WITHOUT HOST NAMES")
        print("=" * 80)

        results = await enricher.enrich_hosts_for_vetting_queue(limit=limit)

        print("\n" + "=" * 80)
        print("ENRICHMENT RESULTS")
        print("=" * 80)
        print(f"Total media processed: {results['total']}")
        print(f"Successfully enriched: {results['enriched']}")
        print(f"Failed to enrich: {results['failed']}")

        if results['total'] > 0:
            success_rate = (results['enriched'] / results['total']) * 100
            print(f"Success rate: {success_rate:.1f}%")

        # Step 3: Verify improvements
        await verify_improvements()

    except Exception as e:
        print(f"\nError during re-enrichment: {e}")
    finally:
        # Close database pool
        await close_db_pool()

if __name__ == "__main__":
    print("Starting host name re-enrichment process...")
    print("This will use structured AI to accurately extract host names.")
    print()

    import argparse
    parser = argparse.ArgumentParser(
        description="Re-enrich host names for media in the vetting queue"
    )
    parser.add_argument(
        "--fix-confidence",
        action="store_true",
        help="Also fix confidence scores for existing host names"
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=50,
        help="Maximum number of media items to process (default: 50)"
    )
    parser.add_argument(
        "-y", "--yes",
        action="store_true",
        help="Skip confirmation prompt"
    )

    args = parser.parse_args()

    print(f"Options:")
    print(f"  Fix confidence scores: {args.fix_confidence}")
    print(f"  Process limit: {args.limit}")
    print()

    if not args.yes:
        response = input("Proceed? (yes/no): ")
        if response.lower() != 'yes':
            print("Aborted.")
            sys.exit(0)

    asyncio.run(main(fix_confidence=args.fix_confidence, limit=args.limit))