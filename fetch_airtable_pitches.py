"""
Fetch Pitch Emails from Airtable Campaign Manager

This script fetches all pitch emails from the "Campaign Manager" table,
specifically from the "Best Pitches" view, and saves them to a text file
for AI prompt evaluation and comparison.

Author: Claude
Date: 2025-09-24
"""

import os
import sys
import logging
from datetime import datetime

# Add the project root to the Python path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from podcast_outreach.legacy.airtable_service import PodcastService
from dotenv import load_dotenv

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

def fetch_and_save_pitch_emails():
    """
    Fetches all pitch emails from Airtable Campaign Manager table
    and saves them to a text file for evaluation.
    """

    # Load environment variables
    load_dotenv()

    try:
        # Initialize PodcastService
        logger.info("Initializing PodcastService...")
        podcast_service = PodcastService()

        # Fetch records from the "Best Pitches" view in Campaign Manager table
        table_name = "Campaign Manager"
        view_name = "Best Pitches"
        field_name = "Pitch Email"

        logger.info(f"Fetching records from table '{table_name}', view '{view_name}'...")
        records = podcast_service.get_records_from_view(table_name, view_name)

        if not records:
            logger.warning("No records found in the specified view.")
            return

        logger.info(f"Found {len(records)} total records in the view.")

        # Extract pitch emails from the records
        pitch_emails = []
        missing_pitch_count = 0

        for i, record in enumerate(records, 1):
            fields = record.get('fields', {})
            pitch_email = fields.get(field_name, '').strip()

            if pitch_email:
                pitch_emails.append(pitch_email)
                logger.debug(f"Record {i}: Pitch email found (length: {len(pitch_email)} chars)")
            else:
                missing_pitch_count += 1
                logger.debug(f"Record {i}: No pitch email found")

        logger.info(f"Successfully extracted {len(pitch_emails)} pitch emails.")
        if missing_pitch_count > 0:
            logger.info(f"Records without pitch emails: {missing_pitch_count}")

        # Create output directory if it doesn't exist
        output_dir = "airtable_exports"
        if not os.path.exists(output_dir):
            os.makedirs(output_dir)
            logger.info(f"Created output directory: {output_dir}")

        # Generate filename with timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_filename = f"{output_dir}/pitch_emails_{timestamp}.txt"

        # Save pitch emails to text file
        with open(output_filename, 'w', encoding='utf-8') as f:
            # Write header information
            f.write("=" * 80 + "\n")
            f.write("AIRTABLE PITCH EMAILS EXPORT\n")
            f.write("=" * 80 + "\n")
            f.write(f"Source Table: {table_name}\n")
            f.write(f"Source View: {view_name}\n")
            f.write(f"Field Name: {field_name}\n")
            f.write(f"Export Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"Total Records in View: {len(records)}\n")
            f.write(f"Pitch Emails Extracted: {len(pitch_emails)}\n")
            f.write(f"Missing Pitch Emails: {missing_pitch_count}\n")
            f.write("=" * 80 + "\n\n")

            # Write each pitch email with a separator
            for i, pitch_email in enumerate(pitch_emails, 1):
                f.write(f"--- PITCH EMAIL #{i} ---\n")
                f.write(pitch_email)
                f.write("\n\n")
                f.write("-" * 40 + "\n\n")

        logger.info(f"Successfully saved {len(pitch_emails)} pitch emails to: {output_filename}")

        # Also create a summary file with statistics
        summary_filename = f"{output_dir}/pitch_emails_summary_{timestamp}.txt"
        with open(summary_filename, 'w', encoding='utf-8') as f:
            f.write("PITCH EMAILS EXPORT SUMMARY\n")
            f.write("=" * 40 + "\n")
            f.write(f"Export Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"Total Records: {len(records)}\n")
            f.write(f"Pitch Emails Found: {len(pitch_emails)}\n")
            f.write(f"Missing Pitch Emails: {missing_pitch_count}\n")
            f.write(f"Success Rate: {(len(pitch_emails)/len(records)*100):.1f}%\n")
            f.write("\n")

            # Calculate average length and other statistics
            if pitch_emails:
                lengths = [len(email) for email in pitch_emails]
                f.write("EMAIL STATISTICS:\n")
                f.write(f"- Average Length: {sum(lengths)/len(lengths):.0f} characters\n")
                f.write(f"- Shortest Email: {min(lengths)} characters\n")
                f.write(f"- Longest Email: {max(lengths)} characters\n")

                # Count emails by length ranges
                short = sum(1 for l in lengths if l < 500)
                medium = sum(1 for l in lengths if 500 <= l < 1000)
                long = sum(1 for l in lengths if 1000 <= l < 2000)
                very_long = sum(1 for l in lengths if l >= 2000)

                f.write("\nLENGTH DISTRIBUTION:\n")
                f.write(f"- Short (<500 chars): {short} emails\n")
                f.write(f"- Medium (500-999 chars): {medium} emails\n")
                f.write(f"- Long (1000-1999 chars): {long} emails\n")
                f.write(f"- Very Long (2000+ chars): {very_long} emails\n")

        logger.info(f"Summary saved to: {summary_filename}")

        # Print summary to console
        print("\n" + "=" * 50)
        print("EXPORT COMPLETE")
        print("=" * 50)
        print(f"Pitch emails saved to: {output_filename}")
        print(f"Summary saved to: {summary_filename}")
        print(f"\nStatistics:")
        print(f"  - Total records in view: {len(records)}")
        print(f"  - Pitch emails extracted: {len(pitch_emails)}")
        print(f"  - Missing pitch emails: {missing_pitch_count}")
        print(f"  - Success rate: {(len(pitch_emails)/len(records)*100):.1f}%")

        return output_filename, len(pitch_emails)

    except Exception as e:
        logger.error(f"Error during pitch email extraction: {e}")
        raise


if __name__ == "__main__":
    try:
        logger.info("Starting Airtable pitch email extraction...")
        output_file, count = fetch_and_save_pitch_emails()
        logger.info(f"Process completed successfully. {count} pitch emails exported.")
    except KeyboardInterrupt:
        logger.info("Process interrupted by user.")
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        sys.exit(1)