"""Extract space-related SAM.gov notices from official public bulk CSV files.

Run with --input-dir containing FY2025.csv, FY2026.csv, FY2027.csv and active.csv.
The output is keyword discovery data, not an authoritative classification of all space contracts.
"""
import argparse
import codecs
import csv
from datetime import date, datetime, timezone
import hashlib
import html
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import quote

PATTERNS = {
    'satellite': r'\bsatellites?\b',
    'spacecraft': r'\bspacecraft\b',
    'satcom': r'\bsatcom\b',
    'cubesat': r'\b(?:cube|nano|micro)sats?\b',
    'spaceflight': r'\bspace\s*flight\b',
    'spaceborne': r'\bspaceborne\b',
    'space_based': r'\bspace[ -]based\b',
    'cislunar': r'\bcis[ -]?lunar\b',
    'microgravity': r'\bmicrogravity\b',
    'astronaut': r'\bastronauts?\b',
    'space_telescope': r'\bspace telescope\b',
    'launch_vehicle': r'\blaunch vehicles?\b',
    'space_launch': r'\bspace launch\b',
    'space_awareness': r'\bspace (?:domain|situational) awareness\b',
    'orbital': r'\borbital (?:safety|debris|mechanics|dynamics|analysis|launch|transfer|maneuver|operations|trajectory|transport|servic)\w*',
    'space_systems': r'\bspace (?:systems|sensors|surveillance|weather|payloads|communications|exploration)\b',
    'space_station': r'\b(?:international )?space station\b',
    'lunar_exploration': r'\b(?:lunar (?:lander|landing|surface|exploration|rover|mission)|moon landing|mars (?:rover|mission|exploration))\b',
}
TECH = re.compile('|'.join('(?P<'+name+'>'+pattern+')' for name, pattern in PATTERNS.items()), re.I)
CONTEXT = re.compile(r'\b(?:NASA|national aeronautics|space force|space command|space center|space centre|spaceport)\b', re.I)
EXCLUDE = re.compile(r'\bexcept satellites?\b|\bsatellite (?:office|clinic|campus|pharmacy|location)s?\b', re.I)
HTML_TAG = re.compile(r'<[^>]+>')
SOURCES = [
    ('FY2025', 'Archived Data/FY2025_archived_opportunities.csv'),
    ('FY2026', 'Archived Data/FY2026_archived_opportunities.csv'),
    ('FY2027', 'Archived Data/FY2027_archived_opportunities.csv'),
    ('active', 'datagov/ContractOpportunitiesFullCSV.csv'),
]
META_FIELDS = ['MatchScope', 'MatchedTerms', 'MatchExcerpt', 'SourceFiles', 'SAMgovURL']


def legacy_decode_error(error):
    # Preserve valid UTF-8, repairing only undecodable legacy byte sequences.
    replacement = []
    for value in error.object[error.start:error.end]:
        try:
            replacement.append(bytes([value]).decode('cp1252'))
        except UnicodeDecodeError:
            replacement.append(chr(value))
    return ''.join(replacement), error.end


codecs.register_error('sam_bulk_legacy', legacy_decode_error)


def decode_bulk_bytes(value):
    return value.decode('utf-8-sig', errors='sam_bulk_legacy')


def in_window(value, start, end):
    try:
        parsed = date.fromisoformat(str(value)[:10])
    except ValueError:
        return False
    return start <= parsed.isoformat() <= end


def terms(text):
    cleaned = EXCLUDE.sub('', html.unescape(HTML_TAG.sub(' ', text or '')))
    return sorted({match.lastgroup for match in TECH.finditer(cleaned)})


def classify(row):
    title = row.get('Title') or ''
    description = row.get('Description') or ''
    found = terms(title)
    scope = 'technical_title'
    excerpt = title
    if not found:
        # Cheap gate avoids running the full expression on clearly unrelated bodies.
        lowered = description.lower()
        if any(seed in lowered for seed in ('satellite','space','satcom','cubesat','nanosat','microsat','orbital','lunar','microgravity','astronaut','launch vehicle','moon landing','mars rover','mars mission')):
            found = terms(description)
        scope = 'technical_description'
        if found:
            plain = html.unescape(HTML_TAG.sub(' ', description))
            match = TECH.search(EXCLUDE.sub('', plain))
            position = match.start() if match else 0
            excerpt = re.sub(r'\s+', ' ', plain[max(0,position-120):position+580]).strip()
    if found:
        return {'match_scope': scope, 'matched_terms': found, 'excerpt': excerpt[:700]}
    organization = ' '.join(str(row.get(k) or '') for k in ['Department/Ind.Agency','Sub-Tier','Office'])
    context = CONTEXT.search(title + ' ' + organization)
    if context:
        return {'match_scope': 'space_context_only', 'matched_terms': [context.group(0).lower()], 'excerpt': title[:700]}
    return None


def process(input_dir, output_dir, database, start='2024-10-28', end='2026-10-28'):
    csv.field_size_limit(32*1024*1024)
    output_dir.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(database)
    db.execute('CREATE TABLE IF NOT EXISTS notices (notice_id TEXT PRIMARY KEY, source_rank INTEGER, scope TEXT, payload TEXT, sources TEXT)')
    manifest = {'retrieved_at': datetime.now(timezone.utc).isoformat(), 'posted_from': start, 'posted_to': end,
                'date_basis': 'SAM.gov PostedDate, inclusive; not award date or action date', 'sources': [],
                'keyword_patterns': PATTERNS, 'source': 'Official SAM.gov public bulk CSV extracts',
                'completeness': 'All rows in the listed downloaded files were scanned; classification is keyword-based and not an exhaustive or manually validated inventory of space contracts.'}
    headers = None
    for rank, (name, relative) in enumerate(SOURCES):
        path = input_dir / (name + '.csv')
        url = 'https://sam.gov/api/prod/fileextractservices/v1/api/download/Contract%20Opportunities/' + quote(relative, safe='/') + '?privacy=Public'
        stats = {'file': path.name, 'url': url, 'bytes': path.stat().st_size,
                 'rows_scanned':0, 'rows_in_window':0, 'matched_rows_before_dedup':0,
                 'missing_notice_ids':0, 'malformed_dates':0, 'malformed_rows':0, 'replacement_character_rows':0}
        digest = hashlib.sha256()
        with path.open('rb') as stream:
            for chunk in iter(lambda: stream.read(8*1024*1024), b''):
                digest.update(chunk)
        stats['sha256'] = digest.hexdigest()
        with path.open(encoding='utf-8-sig', errors='sam_bulk_legacy', newline='') as stream:
            reader = csv.DictReader(stream)
            if not reader.fieldnames or not {'NoticeId','PostedDate','Title','Description','Type'}.issubset(reader.fieldnames):
                raise ValueError('Unrecognized SAM.gov CSV columns: '+path.name)
            if headers is None:
                headers = reader.fieldnames
            elif reader.fieldnames != headers:
                raise ValueError('Source schemas differ; reconcile before exporting.')
            for row in reader:
                stats['rows_scanned'] += 1
                if None in row or any(value is None for value in row.values()):
                    stats['malformed_rows'] += 1
                    continue
                posted = row.get('PostedDate','')
                if not in_window(posted,start,end):
                    if not in_window(posted,'1900-01-01','2100-12-31'):
                        stats['malformed_dates'] += 1
                    continue
                stats['rows_in_window'] += 1
                matched = classify(row)
                if not matched:
                    continue
                if any('\ufffd' in value for value in row.values()):
                    stats['replacement_character_rows'] += 1
                identifier = row.get('NoticeId','').strip()
                if not identifier:
                    stats['missing_notice_ids'] += 1
                    continue
                stats['matched_rows_before_dedup'] += 1
                row.update({'MatchScope':matched['match_scope'], 'MatchedTerms':'; '.join(matched['matched_terms']),
                            'MatchExcerpt':matched['excerpt'], 'SAMgovURL':'https://sam.gov/opp/'+identifier+'/view'})
                previous = db.execute('SELECT source_rank,sources FROM notices WHERE notice_id=?',(identifier,)).fetchone()
                source_files = sorted(set(json.loads(previous[1]) if previous else []) | {path.name})
                if previous is None or rank >= previous[0]:
                    db.execute('INSERT OR REPLACE INTO notices VALUES (?,?,?,?,?)',
                               (identifier, rank, matched['match_scope'],json.dumps(row,ensure_ascii=False),json.dumps(source_files)))
                else:
                    db.execute('UPDATE notices SET sources=? WHERE notice_id=?',(json.dumps(source_files),identifier))
                if stats['matched_rows_before_dedup'] % 1000 == 0:
                    db.commit()
                if stats['rows_scanned'] % 100000 == 0:
                    print(json.dumps({'source':name,'rows':stats['rows_scanned'],'matches':stats['matched_rows_before_dedup']}),flush=True)
        db.commit()
        manifest['sources'].append(stats)
        print(json.dumps({'source_finished':name,**{k:stats[k] for k in ['rows_scanned','rows_in_window','matched_rows_before_dedup','malformed_rows','malformed_dates']}}),flush=True)
    fields = headers + META_FIELDS
    context_fields = ['NoticeId','Title','Department/Ind.Agency','Sub-Tier','Office','PostedDate','Type','Active','ResponseDeadLine','MatchScope','MatchedTerms','MatchExcerpt','SourceFiles','SAMgovURL']
    filenames = ['space_technology_notices.csv','space_award_notices.csv','space_context_review.csv']
    handles = [(output_dir / name).open('w',encoding='utf-8-sig',newline='') for name in filenames]
    writers = [csv.DictWriter(handle,fieldnames=fieldnames,extrasaction='ignore') for handle,fieldnames in zip(handles,[fields,fields,context_fields])]
    for writer in writers:
        writer.writeheader()
    counts = {name:0 for name in filenames}
    dates, months, scopes, types = [], {}, {}, {}
    try:
        for payload, source_files in db.execute('SELECT payload,sources FROM notices ORDER BY json_extract(payload,\'$.PostedDate\') DESC, notice_id'):
            row = json.loads(payload)
            row['SourceFiles'] = '; '.join(json.loads(source_files))
            if row['MatchScope'] == 'space_context_only':
                writers[2].writerow(row)
                counts[filenames[2]] += 1
            else:
                writers[0].writerow(row)
                counts[filenames[0]] += 1
                scopes[row['MatchScope']] = scopes.get(row['MatchScope'],0)+1
                types[row['Type']] = types.get(row['Type'],0)+1
                dates.append(row['PostedDate'][:10])
                month = row['PostedDate'][:7]
                months[month] = months.get(month,0)+1
                if row['Type'].strip().lower() == 'award notice':
                    writers[1].writerow(row)
                    counts[filenames[1]] += 1
    finally:
        for handle in handles:
            handle.close()
        db.close()
    manifest.update({'output_counts':counts,'technical_match_scopes':scopes,'notice_types':types,
                     'monthly_technical_notice_counts':dict(sorted(months.items())),
                     'earliest_matched_posting':min(dates) if dates else None,'latest_matched_posting':max(dates) if dates else None,
                     'deduplication':'One row per NoticeId among date- and keyword-matching records. Current matching extract rows take precedence, then the later matching fiscal-year archive. All matching source file names are retained.', 'text_decoding':'Valid UTF-8 is preserved; undecodable legacy bytes are mapped from Windows-1252 (undefined Windows-1252 values retain their byte code points).'})
    (output_dir/'source_manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print(json.dumps({'finished':True,**counts,'earliest':manifest['earliest_matched_posting'],'latest':manifest['latest_matched_posting']}),flush=True)
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input-dir',type=Path,required=True)
    parser.add_argument('--output-dir',type=Path,required=True)
    parser.add_argument('--database',type=Path,required=True)
    parser.add_argument('--start',default='2024-10-28')
    parser.add_argument('--end',default='2026-10-28')
    args = parser.parse_args()
    process(args.input_dir,args.output_dir,args.database,args.start,args.end)
