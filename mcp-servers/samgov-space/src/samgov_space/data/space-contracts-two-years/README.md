# Two years of space-related SAM.gov notices

Downloaded October 28, 2026, from official SAM.gov public bulk extracts. No personal API key was used.

Requested posting window: **October 28, 2024–October 28, 2026**, inclusive. Matching notices in these extracts run from **2024-10-28 through 2026-10-27**. There are matches in every calendar month touched by the window. This is real historical data, not the earlier one-month API snapshot.

## Files

| File | Records | Purpose |
| --- | ---: | --- |
| `space_technology_notices.csv` | 4945 | Space-technology keyword matches in the notice title or description, including solicitations, sources sought, special notices, justifications and awards. Full source descriptions are retained. |
| `space_award_notices.csv` | 156 | The subset whose source notice type is **Award Notice**, using the posting-date window above. |
| `space_award_notices_awarded_in_window.csv` | 153 | Award notices whose source **AwardDate** also falls inside October 28, 2024–October 28, 2026. Start here if your interest is awarded work. |
| `space_context_review.csv` | 4784 | Additional NASA, Space Force, space-center and similar organizational/facility references without a technical keyword match. These are separate from the main technical dataset. Descriptions are omitted from this review file. |
| `source_manifest.json` | — | Original source URLs, file sizes and SHA-256 hashes; scan/validation counts; monthly counts; matching expressions; and deduplication rules. |
| `filter_bulk.py` | — | Reusable filter for the original bulk CSVs. Requires Python 3.10+ and its standard library. |

## How to use

Open a CSV in Excel or import it into your analysis tool. Files use UTF-8 with a BOM. Source `Description` fields contain full text and sometimes HTML; quoted multiline fields are normal CSV. Dollar values and dates retain the source representation.

Useful filters:

- `MatchScope = technical_title`: 1295 notices with a technical phrase directly in the title.
- `MatchScope = technical_description`: 3650 further candidates found in the full description. Review these for incidental mentions.
- `Type = Solicitation` or `Combined Synopsis/Solicitation`: procurement notices rather than award announcements.
- `Type = Award Notice`: award announcements, with award number, date, amount and awardee when supplied by SAM.gov.
- `Active` and `ResponseDeadLine`: source status and deadline; an active record does not necessarily have an open response deadline.

`MatchedTerms` names the technical keyword groups, `MatchExcerpt` shows nearby evidence, `SourceFiles` identifies the matching extracts, and `SAMgovURL` opens the source notice.

## Scope and limits

These are **SAM.gov notices**, not a complete government contract-award registry or a set of signed contract documents. An award announcement is not necessarily a unique contract; multiple notices can refer to the same award number. Do not sum notice-level award amounts as if every row were a distinct contract.

The main window is based on **PostedDate**, not contract start, transaction/action date, or award date. The additional award-date file applies both the posting-date and award-date tests. Its coverage is limited to matching award notices in these extracts.

Space classification is keyword based. It covers satellites/SATCOM, spacecraft, launch vehicles, spaceflight, space domain/situational awareness, orbital activities, lunar exploration, space systems and related topics. The filter checks both titles and full descriptions, suppresses explicit “except satellite” phrases and obvious satellite-office/clinic references, and avoids treating medical orbital implants as spacecraft work. It still has false positives and false negatives. No claim of a manually validated or exhaustive space-market inventory is made.

Records are deduplicated by `NoticeId` among date- and keyword-matching rows. Current matching extract rows take precedence over matching archive rows, followed by later fiscal-year archive rows. All matching source-file names are retained. This is the latest retained matching notice per ID, not every historical revision.

Bulk files are snapshots and can lag recent postings. The latest matched source posting in this download is 2026-10-27; the requested end date is October 28. Files were parsed with valid UTF-8 preserved and undecodable legacy punctuation repaired from Windows-1252 rather than replaced with unknown-character symbols. Any remaining replacement characters already present in source text are counted in the manifest.

## Official sources

[SAM.gov Contract Opportunities Data Services](https://sam.gov/data-services/Contract%20Opportunities) publishes the public CSV extracts used here:

- [FY2025 archived notices](https://sam.gov/api/prod/fileextractservices/v1/api/download/Contract%20Opportunities/Archived%20Data/FY2025_archived_opportunities.csv?privacy=Public)
- [FY2026 archived notices](https://sam.gov/api/prod/fileextractservices/v1/api/download/Contract%20Opportunities/Archived%20Data/FY2026_archived_opportunities.csv?privacy=Public)
- [FY2027 archived notices](https://sam.gov/api/prod/fileextractservices/v1/api/download/Contract%20Opportunities/Archived%20Data/FY2027_archived_opportunities.csv?privacy=Public)
- [Current full public extract](https://sam.gov/api/prod/fileextractservices/v1/api/download/Contract%20Opportunities/datagov/ContractOpportunitiesFullCSV.csv?privacy=Public)

Every source row in these four files was scanned. The two older fiscal-year files are large; the filtered deliverables are much smaller. Original bulk file hashes and exact scan counts are in `source_manifest.json`.

To reproduce after downloading the source files as `FY2025.csv`, `FY2026.csv`, `FY2027.csv` and `active.csv`:

```sh
python filter_bulk.py --input-dir raw --output-dir filtered --database space_matches.sqlite --start 2024-10-28 --end 2026-10-28
```

Use a fresh database for a new independent extraction. This produces the main three CSV files and source manifest; the additional award-date subset is obtained by retaining Award Notice rows whose `AwardDate` is inside the same date interval.
