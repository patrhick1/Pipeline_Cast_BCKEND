# Apollo Enrichment Workflow

## Overview

This workflow allows you to enrich 9,046 guests without emails using Apollo.io, working around Apollo's 1,000 record limit by splitting into batches of 900.

## Step 1: Export Batches for Apollo

Run the export script to create 11 CSV batches in `apollo_exports/` folder:

```bash
venv/Scripts/python.exe export_for_apollo.py
```

**Output:**
- Creates `apollo_exports/` folder
- Generates 11 CSV files:
  - `apollo_batch_01_of_11.csv` (900 records)
  - `apollo_batch_02_of_11.csv` (900 records)
  - ...
  - `apollo_batch_11_of_11.csv` (46 records)
- Total: 9,046 guests without emails

## Step 2: Upload to Apollo.io

For each batch file:

1. Go to Apollo.io
2. Upload the CSV (e.g., `apollo_batch_01_of_11.csv`)
3. Run enrichment to get emails
4. Download the enriched results as CSV

**Naming Convention (recommended):**
When downloading from Apollo, save as:
- `apollo_enriched_batch_01.csv`
- `apollo_enriched_batch_02.csv`
- etc.

**Important:** Keep the enriched files separate from the export batch files!

## Step 3: Place Results in Folder

After enriching all batches in Apollo, place all the downloaded Apollo result CSVs into the `apollo_exports/` folder.

**Example folder structure:**
```
apollo_exports/
├── apollo_batch_01_of_11.csv          (export - will be ignored)
├── apollo_batch_02_of_11.csv          (export - will be ignored)
├── ...
├── apollo_enriched_batch_01.csv       (result - will be imported)
├── apollo_enriched_batch_02.csv       (result - will be imported)
├── apollo_enriched_batch_03.csv       (result - will be imported)
└── ...
```

**Note:** The import script automatically:
- ✅ Processes files named `apollo_enriched_*.csv`
- ❌ Skips files named `apollo_batch_*.csv` (export files)

## Step 4: Import Results Back to Excel

Run the import script to merge all Apollo results into `deduplicated_guests_lead_list.xlsx`:

```bash
venv/Scripts/python.exe import_from_apollo.py
```

**What it does:**
1. Finds all Apollo result CSVs in `apollo_exports/`
2. Combines all batches into one dataset
3. Matches records by ID (row index)
4. Updates:
   - `guest_email` (if found in Apollo)
   - `guest_linkedin_url` (if found in Apollo)
   - `company_size` (if found in Apollo)
5. Marks all as `enrichment_attempted = "Yes"`
6. Preserves all existing data and sheets

**Output:**
- Updated Excel file with new emails
- Summary of how many fields were enriched
- New email coverage percentage

## Expected Results

**Before Apollo Enrichment:**
- Guests with email: 907 (9.1%)
- Guests without email: 9,046 (90.9%)

**After Apollo Enrichment (estimated):**
- Assuming 50-70% Apollo match rate
- Expected new emails: 4,523 - 6,332
- Total emails after: 5,430 - 7,239 (54.6% - 72.7%)

## Data Quality

**Records sent to Apollo:**
- 77.9% have company name (7,044 records)
- 39.0% have LinkedIn URL (3,528 records)
- 85.0% have job title (7,692 records)

Records with company OR LinkedIn have best enrichment chances!

## Troubleshooting

### Problem: Import script says "No Apollo result CSV files found"

**Cause:** Apollo result files start with `apollo_batch_` which the script filters out.

**Solution:** Rename your Apollo results to something like:
- `apollo_enriched_batch_01.csv`
- `apollo_results_batch_01.csv`
- Anything that doesn't start with `apollo_batch_`

### Problem: Column name mismatch

**Error:** "Required column not found: Email"

**Solution:** Open `import_from_apollo.py` and update column names (lines 30-32):
```python
APOLLO_EMAIL = 'Email'  # Change to match Apollo's column name
APOLLO_LINKEDIN = 'LinkedIn Url'  # Change if different
APOLLO_COMPANY_SIZE = 'Company Size'  # Change if different
```

### Problem: Some records not updating

**Cause:** ID column might be missing or mismatched

**Solution:** The `id` column in Apollo results must match the row index from the original export. Don't remove or modify this column in Apollo.

## Tips for Best Results

1. **Process in Order**: Upload and enrich batches 1-11 in sequence for easier tracking
2. **Check Results**: Before importing all batches, test with batch 1 first
3. **Keep Backups**: Make a backup copy of `deduplicated_guests_lead_list.xlsx` before importing
4. **Clean Folder**: Remove export batch files from `apollo_exports/` before importing to avoid confusion
5. **Verify Columns**: After Apollo enrichment, check that the `id` column is still present in results

## Next Steps After Apollo Import

Once Apollo results are imported:

1. **Run PDL enrichment again** for remaining guests without emails:
   ```bash
   venv/Scripts/python.exe enrich_deduplicated_guests.py
   ```
   PDL tracking will skip Apollo-enriched records automatically!

2. **Check final email coverage**:
   - Open `deduplicated_guests_lead_list.xlsx`
   - Count guests with emails
   - Target: 70%+ email coverage

3. **Segment by data quality**:
   - Guests with email + LinkedIn (highest quality)
   - Guests with email only (medium quality)
   - Guests without email (low quality - manual research needed)

## File Summary

**Scripts:**
- `export_for_apollo.py` - Splits guests into 11 batches of 900 for Apollo
- `import_from_apollo.py` - Imports Apollo results back to Excel

**Data:**
- `deduplicated_guests_lead_list.xlsx` - Main lead list (updated by import)
- `apollo_exports/apollo_batch_*.csv` - Export files for Apollo (11 files)
- `apollo_exports/apollo_enriched_*.csv` - Results from Apollo (you create these)
