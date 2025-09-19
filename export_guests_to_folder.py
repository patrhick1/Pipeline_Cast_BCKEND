#!/usr/bin/env python3
"""
Export Guest Contacts to a specific folder
"""

import os
from datetime import datetime

# Import the export function
from export_guest_contacts import export_guest_contacts, get_guest_statistics

def main():
    """Export guests to an exports folder."""

    # Create exports folder if it doesn't exist
    export_dir = "exports"
    if not os.path.exists(export_dir):
        os.makedirs(export_dir)
        print(f"Created directory: {os.path.abspath(export_dir)}")

    # Generate filename with timestamp
    filename = f"podcast_guests_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    filepath = os.path.join(export_dir, filename)

    print("\n" + "="*60)
    print("PODCAST GUEST CONTACTS EXPORTER")
    print("="*60)
    print(f"Exporting to: {os.path.abspath(filepath)}")

    # Get statistics first
    get_guest_statistics()

    # Export contacts to Excel
    export_guest_contacts(
        output_file=filepath,
        min_confidence=0.7,  # Only export high-confidence matches
        format="excel"  # Use Excel format for better Unicode handling
    )

    print(f"\n[SUCCESS] Excel file saved to: {os.path.abspath(filepath)}")
    print("\nYou can find all exports in the 'exports' folder")

if __name__ == "__main__":
    main()