#!/usr/bin/env python3
"""
Export Podcast Guest Contacts for Outreach

This script exports all enriched guest contacts from the database to CSV or Excel
for outreach campaigns. It reads from the episodes.guest_contacts JSONB column.
"""

import csv
import json
from datetime import datetime
import os
import sys
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
import html

# Load environment variables
load_dotenv()


def export_guest_contacts(output_file: str = None, min_confidence: float = 0.5, format: str = "excel"):
    """
    Export all guest contacts with LinkedIn profiles to CSV or Excel.

    Args:
        output_file: Output filename (defaults to timestamped filename)
        min_confidence: Minimum confidence score to include (0.0 to 1.0)
        format: Output format - "excel" or "csv" (default: "excel")
    """
    if not output_file:
        ext = "xlsx" if format == "excel" else "csv"
        output_file = f"podcast_guests_{datetime.now().strftime('%Y%m%d_%H%M%S')}.{ext}"

    # Get database connection
    conn = psycopg2.connect(
        dbname=os.environ.get("PGDATABASE"),
        user=os.environ.get("PGUSER"),
        password=os.environ.get("PGPASSWORD"),
        host=os.environ.get("PGHOST"),
        port=os.environ.get("PGPORT"),
        cursor_factory=RealDictCursor
    )
    cursor = conn.cursor()

    # Query to get all episodes with guest contacts including AI summaries
    query = """
    SELECT
        e.episode_id,
        m.media_id,
        m.name as podcast_name,
        m.website as podcast_website,
        m.contact_email as podcast_email,
        m.description as podcast_description,
        m.category as podcast_category,
        e.title as episode_title,
        e.publish_date,
        e.guest_names,
        e.episode_summary,
        e.ai_episode_summary,
        e.guest_contacts,
        jsonb_array_elements(e.guest_contacts) as guest
    FROM episodes e
    JOIN media m ON e.media_id = m.media_id
    WHERE e.guest_contacts IS NOT NULL
    AND jsonb_array_length(e.guest_contacts) > 0
    AND e.publish_date >= CURRENT_DATE - INTERVAL '12 months'
    ORDER BY e.publish_date DESC
    """

    try:
        cursor.execute(query)
        rows = cursor.fetchall()

        if not rows:
            print("No enriched guest contacts found in database")
            return

        # Process and flatten the data
        guest_records = []
        unique_guests = set()  # Track unique guests by name+linkedin

        for row in rows:
            guest_data = row['guest']

            # Skip if no LinkedIn or low confidence
            if not guest_data.get('linkedin_url'):
                continue

            confidence = float(guest_data.get('confidence', 0))
            if confidence < min_confidence:
                continue

            # Create unique key to avoid duplicates
            unique_key = f"{guest_data.get('name')}|{guest_data.get('linkedin_url')}"
            if unique_key in unique_guests:
                continue
            unique_guests.add(unique_key)

            # Get AI episode summary (prioritize this for insights)
            ai_summary = row.get('ai_episode_summary', '') or ''
            # Decode HTML entities and clean up
            ai_summary = html.unescape(ai_summary) if ai_summary else ''
            ai_summary_clean = ' '.join(ai_summary.split()) if ai_summary else ''  # Clean whitespace only, NO TRUNCATION

            # Get regular episode summary
            episode_summary = row.get('episode_summary', '') or ''
            # Decode HTML entities and clean up
            episode_summary = html.unescape(episode_summary) if episode_summary else ''
            episode_summary_clean = ' '.join(episode_summary.split()) if episode_summary else ''  # Clean whitespace only, NO TRUNCATION

            # Clean up episode title too
            episode_title = html.unescape(row['episode_title']) if row['episode_title'] else ''

            # Create flat record for CSV/Excel with each property in its own column
            record = {
                'guest_name': guest_data.get('name', ''),
                'guest_email': guest_data.get('email', ''),
                'guest_company': guest_data.get('company', ''),
                'guest_title': guest_data.get('title', ''),
                'guest_linkedin_url': guest_data.get('linkedin_url', ''),
                'guest_twitter_url': guest_data.get('twitter_url', ''),
                'guest_website': guest_data.get('website', ''),
                'confidence_score': f"{confidence * 100:.0f}%",
                'data_source': guest_data.get('source', 'unknown'),
                'podcast_name': row['podcast_name'],  # This already comes from media.name in the query
                'episode_id': row['episode_id'],
                'episode_title': episode_title,
                'episode_summary': episode_summary_clean,  # Regular episode summary
                'ai_episode_summary': ai_summary_clean,  # AI-generated summary of the episode
                'podcast_website': row['podcast_website'] or '',
                'enriched_date': row['publish_date'].strftime('%m/%d/%Y') if row['publish_date'] else ''
            }

            guest_records.append(record)

        # Sort by confidence (highest first)
        guest_records.sort(key=lambda x: float(x['confidence_score'].rstrip('%')), reverse=True)

        # Write to Excel or CSV with each property in its own column
        if guest_records:
            fieldnames = [
                # Guest Information
                'guest_name',
                'guest_email',
                'guest_company',
                'guest_title',
                'guest_linkedin_url',
                'guest_twitter_url',
                'guest_website',
                # Metadata
                'confidence_score',
                'data_source',
                # Podcast/Episode Information
                'podcast_name',
                'episode_id',
                'episode_title',
                'episode_summary',  # Added regular summary
                'ai_episode_summary',
                'podcast_website',
                'enriched_date'
            ]

            if format == "excel":
                # Create Excel workbook
                wb = Workbook()
                ws = wb.active
                ws.title = "Podcast Guests"

                # Define header style
                header_font = Font(bold=True, color="FFFFFF")
                header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")

                # Write headers with formatting
                for col_num, header in enumerate(fieldnames, 1):
                    cell = ws.cell(row=1, column=col_num, value=header.replace('_', ' ').title())
                    cell.font = header_font
                    cell.fill = header_fill
                    cell.alignment = Alignment(horizontal='center', vertical='center')

                # Write data rows
                for row_num, record in enumerate(guest_records, 2):
                    for col_num, field in enumerate(fieldnames, 1):
                        value = record.get(field, '')
                        cell = ws.cell(row=row_num, column=col_num, value=value)
                        # Add text wrapping for long content fields
                        if field in ['episode_summary', 'ai_episode_summary']:
                            cell.alignment = Alignment(wrap_text=True, vertical='top')

                # Auto-adjust column widths
                for column in ws.columns:
                    max_length = 0
                    column = [cell for cell in column]
                    for cell in column:
                        try:
                            cell_length = len(str(cell.value))
                            # For very long content (like summaries), use a reasonable width
                            if cell_length > 100:
                                max_length = max(max_length, 80)  # Use 80 chars for long content columns
                            else:
                                max_length = max(max_length, cell_length)
                        except:
                            pass
                    adjusted_width = max_length + 2  # NO CAPPING - full width or reasonable for long text
                    ws.column_dimensions[get_column_letter(column[0].column)].width = adjusted_width

                # Save the workbook
                wb.save(output_file)

            else:  # CSV format
                with open(output_file, 'w', newline='', encoding='utf-8') as csvfile:
                    writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                    writer.writeheader()
                    writer.writerows(guest_records)

            # Print statistics
            print("\n" + "="*60)
            print("GUEST CONTACTS EXPORT COMPLETE")
            print("="*60)
            print(f"Total unique guests exported: {len(guest_records)}")
            print(f"Output file: {output_file}")
            print(f"Full path: {os.path.abspath(output_file)}")
            print(f"Minimum confidence: {min_confidence * 100:.0f}%")

            # Count contacts by type
            with_email = sum(1 for g in guest_records if g['guest_email'])
            with_twitter = sum(1 for g in guest_records if g['guest_twitter_url'])
            with_website = sum(1 for g in guest_records if g['guest_website'])

            print(f"\nContact Information Available:")
            print(f"  LinkedIn: {len(guest_records)} (100% - required)")
            print(f"  Email: {with_email}")
            print(f"  Twitter: {with_twitter}")
            print(f"  Website: {with_website}")

            # Show top guests
            print("\nTop 10 High-Confidence Guests:")
            print("-"*80)
            for i, guest in enumerate(guest_records[:10], 1):
                try:
                    print(f"{i:2}. {guest['guest_name']:<25} | {guest.get('guest_company', 'N/A'):<20} | {guest['confidence_score']}")
                    print(f"    Podcast: {guest['podcast_name'][:50]}")
                    print(f"    Episode: {guest['episode_title'][:60]}...")
                    if guest['guest_linkedin_url']:
                        print(f"    LinkedIn: {guest['guest_linkedin_url']}")
                    if guest.get('ai_episode_summary'):
                        print(f"    AI Summary: {guest['ai_episode_summary'][:100]}...")
                    print()  # Empty line between entries
                except UnicodeEncodeError:
                    # Handle Unicode encoding issues gracefully
                    print(f"{i:2}. {guest['guest_name']} - [Unicode display error]")
                    print()

            print("\n[OK] Ready for outreach campaigns!")

        else:
            print("No guest contacts met the criteria for export")

    finally:
        conn.close()


def get_guest_statistics():
    """Get statistics about enriched guests in the database."""

    # Get database connection
    conn = psycopg2.connect(
        dbname=os.environ.get("PGDATABASE"),
        user=os.environ.get("PGUSER"),
        password=os.environ.get("PGPASSWORD"),
        host=os.environ.get("PGHOST"),
        port=os.environ.get("PGPORT"),
        cursor_factory=RealDictCursor
    )
    cursor = conn.cursor()

    stats_query = """
    WITH expanded_guests AS (
        SELECT
            e.episode_id,
            jsonb_array_elements(e.guest_contacts) as guest
        FROM episodes e
        WHERE e.guest_contacts IS NOT NULL
        AND jsonb_array_length(e.guest_contacts) > 0
    ),
    guest_stats AS (
        SELECT
            COUNT(DISTINCT episode_id) as episodes_with_guests,
            COUNT(DISTINCT guest->>'name') as unique_guests,
            COUNT(DISTINCT guest->>'linkedin_url') as linkedin_profiles,
            AVG((guest->>'confidence')::float) as avg_confidence
        FROM expanded_guests
    )
    SELECT * FROM guest_stats;
    """

    try:
        cursor.execute(stats_query)
        stats = cursor.fetchone()

        print("\n" + "="*60)
        print("GUEST ENRICHMENT DATABASE STATISTICS")
        print("="*60)
        print(f"Episodes with enriched guests: {stats['episodes_with_guests']}")
        print(f"Total unique guests: {stats['unique_guests']}")
        print(f"Guests with LinkedIn profiles: {stats['linkedin_profiles']}")
        if stats['avg_confidence']:
            print(f"Average confidence score: {stats['avg_confidence'] * 100:.1f}%")
        print("="*60)

    finally:
        conn.close()


def main():
    """Main execution function."""

    print("\n" + "="*60)
    print("PODCAST GUEST CONTACTS EXPORTER")
    print("="*60)

    # Get statistics first
    get_guest_statistics()

    # Export contacts to Excel with timestamp to avoid file conflicts
    export_guest_contacts(
        output_file=f"podcast_guests_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx",
        min_confidence=0.7,  # Only export high-confidence matches
        format="excel"  # Use Excel format to handle Unicode properly
    )


if __name__ == "__main__":
    main()