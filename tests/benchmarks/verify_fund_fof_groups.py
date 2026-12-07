"""V15 FOF-only entry; uses existing local group fixture, no FIP rerun."""
import argparse
import json
from pathlib import Path
from tests.benchmarks.verify_fund_fip_groups import verify

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('handoff','provider-root','state'):p.add_argument('--'+key,type=Path,required=True)
    a=p.parse_args();print(json.dumps(verify(a.handoff.resolve(),a.provider_root.resolve(),a.state.resolve(),expected_version=15),indent=2))
