"""Install one ordinary source-owned synthetic numeric bundle for a real owner."""
import json
from dataclasses import asdict
from pathlib import Path


def install(state,owner):
    from traderesearch_data.bundles import parse_bundle_manifest,bundle_content_fingerprint
    from traderesearch_data.execution import BundleInstallation
    from traderesearch_data.research.columns import ResearchColumn
    raw=dict(schema_version=2,bundle_id='isolated-synthetic',version='1',label='Synthetic only',provisioner='user',
        execution_location='server',entrypoints=[],members=[dict(id='numeric',kind='market_data',data_type='synthetic.numeric.v1',
        frequency=None,related_members=[],integrations={'research_columns':'managed_fixture_reader:open_snapshot'},
        update_policy=dict(mode='immutable_snapshot',revision_policy='content_digest',max_staleness_seconds=None,replay_policy='frozen_input'),
        data_columns=[dict(key='value',value_type='float64',source_column='value',native_column=None,factor_name_token='Value',adjustment=None)])],
        product_bindings=[dict(product_ref=p,member_id='numeric',source_product_ref=p) for p in ('A','C','B')])
    bundle=parse_bundle_manifest(raw)
    installation=BundleInstallation('isolated-manager','isolated-local-runtime','synthetic-install','isolated-synthetic','1',bundle_content_fingerprint(bundle),owner)
    folder=Path(state)/'inventory/synthetic';folder.mkdir(parents=True)
    (folder/'bundle.json').write_text(json.dumps(raw))
    (folder/'research-installation.json').write_text(json.dumps(dict(installation=asdict(installation),snapshot_id='synthetic',
        content_revision='synthetic-v1',snapshot_root=str(folder),reader_integration='research_columns')))
    rows=[dict(product_ref=p,economic_date=day,value=value,source_ref='synthetic-only')
        for day,values in [('2026-01-01',[2.,2.,3.]),('2026-01-02',[1.,None,2.])]
        for p,value in zip(('A','C','B'),values)]
    (folder/'rows.json').write_text(json.dumps(rows))
    (Path(state)/'managed_fixture_reader.py').write_text('''import json
from pathlib import Path
from traderesearch_data.research.columns import digest
class Reader:
    def __init__(self,root): self.root=Path(root)
    def read(self,member_id,**kwargs):
        rows=json.loads((self.root/'rows.json').read_text())
        return {'rows':rows,'read_receipt':dict(member_id=member_id,**kwargs,snapshot_id='synthetic',content_revision='synthetic-v1',rows=len(rows),normalized_rows_sha256=digest(rows))}
def open_snapshot(root): return Reader(root)
''')
    from sources.registry import installed_bundles
    installed_bundles(refresh=True)
    return ResearchColumn(installation,'numeric','value','synthetic','synthetic-v1',('A','C','B'),'observed_retrospective')
