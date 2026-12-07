"""Small local-only acceptance helpers; source contracts remain source-owned."""
from pathlib import Path
import subprocess
from tests.benchmarks.verify_fund_fee_snapshot import sha

READER_FILES=('src/__init__.py','src/scrape/__init__.py','src/scrape/fund_data/__init__.py',
    'src/scrape/fund_data/bundle/__init__.py','src/scrape/fund_data/bundle/adapter.py','src/scrape/fund_data/bundle/columns.py')


def export_reader(provider_root,revision,export):
    """Read exactly the declared commit, leaving a dirty provider tree untouched."""
    export=Path(export)
    if export.exists():raise ValueError('fresh pinned reader directory required')
    for name in READER_FILES:
        data=subprocess.check_output(['git','show',revision+':'+name],cwd=provider_root)
        target=export/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
    return {name:sha(export/name) for name in READER_FILES}


def cash_clock_difference(reader,offset_asof):
    """Record source output without correcting it; civil labels are not UTC dates."""
    from datetime import timezone
    from traderesearch_data.research.columns import aware,digest
    utc=aware(offset_asof).astimezone(timezone.utc).isoformat()
    modes={}
    for label,cutoff in [('utc',utc),('offset',offset_asof)]:
        rows=reader.read('cash',mode='observed_after_capture',as_of=cutoff)['rows']
        modes[label]={'as_of':cutoff,'rows':rows,'sha256':digest(rows)}
    left={digest(r):r for r in modes['utc']['rows']};right={digest(r):r for r in modes['offset']['rows']}
    delta=[right[k] for k in sorted(right.keys()-left.keys())]+[left[k] for k in sorted(left.keys()-right.keys())]
    return {'same_instant':aware(utc)==aware(offset_asof),'same_rows':left.keys()==right.keys(),
        'utc_asof':utc,'offset_asof':offset_asof,'utc_rows':len(left),'offset_rows':len(right),
        'utc_sha256':modes['utc']['sha256'],'offset_sha256':modes['offset']['sha256'],
        'different_rows':delta,'historical_publication_inferred':False}
