#!/usr/bin/env python3
"""
Run the guest enrichment process
"""

import asyncio
import logging
import sys
import os
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Add project root to path
project_root = os.path.abspath(os.path.dirname(__file__))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from podcast_outreach.services.enrichment.guest_enricher import GuestEnricher


def get_enrichment_statistics():
    """Get current enrichment statistics from the database."""
    conn = psycopg2.connect(
        dbname=os.environ.get("PGDATABASE"),
        user=os.environ.get("PGUSER"),
        password=os.environ.get("PGPASSWORD"),
        host=os.environ.get("PGHOST"),
        port=os.environ.get("PGPORT"),
        cursor_factory=RealDictCursor
    )

    cursor = conn.cursor()

    # Get enrichment status counts
    cursor.execute("""
        SELECT
            COUNT(*) FILTER (WHERE guest_enrichment_status = 'pending' OR guest_enrichment_status IS NULL) as pending,
            COUNT(*) FILTER (WHERE guest_enrichment_status = 'completed') as completed,
            COUNT(*) FILTER (WHERE guest_enrichment_status = 'failed') as failed,
            COUNT(*) FILTER (WHERE guest_enrichment_status = 'skipped') as skipped,
            COUNT(*) FILTER (WHERE guest_enrichment_status = 'in_progress') as in_progress,
            COUNT(*) FILTER (WHERE guest_enrichment_attempts >= 2) as max_attempts_reached
        FROM episodes
        WHERE guest_names IS NOT NULL AND guest_names <> '';
    """)

    stats = cursor.fetchone()

    cursor.close()
    conn.close()

    return stats


async def main():
    """Main function to run guest enrichment."""

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )

    print("\n" + "="*60)
    print("PODCAST GUEST ENRICHMENT SERVICE")
    print("="*60)

    # Show current statistics
    print("\nCurrent Enrichment Status:")
    stats = get_enrichment_statistics()
    print(f"  Pending: {stats['pending']}")
    print(f"  Completed: {stats['completed']}")
    print(f"  Failed (2+ attempts): {stats['max_attempts_reached']}")
    print(f"  Skipped: {stats['skipped']}")
    print(f"  In Progress: {stats['in_progress']}")

    # Get limit from command line or use default
    limit = 1500
    if len(sys.argv) > 1:
        try:
            limit = int(sys.argv[1])
        except ValueError:
            print(f"Invalid limit: {sys.argv[1]}, using default {limit}")

    print(f"\nProcessing up to {limit} episodes...")
    print("Episodes with 2+ failed attempts will be skipped.")
    print("="*60 + "\n")

    enricher = GuestEnricher()

    # Run enrichment
    results = await enricher.enrich_episodes_with_guests(limit=limit)

    # Print results
    print("\n" + "="*60)
    print("ENRICHMENT RESULTS")
    print("="*60)
    print(f"Total episodes processed: {results.get('episodes_processed', 0)}")
    print(f"Successfully enriched: {results.get('enriched', 0)}")
    print(f"Failed/Skipped: {results.get('failed', 0)}")
    print(f"Total guests found: {results.get('guests_found', 0)}")
    print(f"LinkedIn profiles found: {results.get('linkedin_profiles_found', 0)}")

    if results.get('guests_found', 0) > 0:
        linkedin_rate = (results.get('linkedin_profiles_found', 0) / results['guests_found']) * 100
        print(f"LinkedIn discovery rate: {linkedin_rate:.1f}%")

    print("="*60)

    # Show updated statistics
    print("\nUpdated Enrichment Status:")
    stats = get_enrichment_statistics()
    print(f"  Pending: {stats['pending']}")
    print(f"  Completed: {stats['completed']}")
    print(f"  Failed (2+ attempts): {stats['max_attempts_reached']}")
    print(f"  Skipped: {stats['skipped']}")

    # Show how to export
    print("\nTo export enriched guests to Excel, run:")
    print("  venv/Scripts/python.exe export_guest_contacts.py")


if __name__ == "__main__":
    asyncio.run(main())