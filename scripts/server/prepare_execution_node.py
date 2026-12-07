"""Prepare only new local metadata; never enroll, read secrets or copy prices."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from scripts.server.execution_node_inventory import review,_json
from traderesearch_data.execution import deployment_from_dict


def prepare(*,target_path,bundle_path,installation_path,bindings_path,member_id,data_root,output,service_port=8000):
    target=_json(target_path);parsed=deployment_from_dict(target)
    installation=_json(installation_path)
    if (installation['authority'],installation['node_id'])!=(parsed.manager_id,parsed.node_id):
        raise ValueError('target and source installation authority/node differ')
    if type(service_port)is not int or not 1<=service_port<=65535:raise ValueError('invalid routing port')
    if Path(output).exists():raise FileExistsError('new owned preparation directory required')
    result=review(bundle_path=bundle_path,installation_path=installation_path,bindings_path=bindings_path,member_id=member_id,data_root=data_root)
    output=Path(output);output.mkdir(parents=True,mode=0o700)
    (output/'inventory.json').write_text(json.dumps(result,indent=2)+'\n')
    complete=bool(result['records'])and all(row['state']=='candidate'for row in result['records'])
    if complete:
        descriptor=dict(target=target,service_port=service_port,offers=result['offers'],runtime_adapters=result['runtime_adapters'],market_endpoint='')
        (output/'node.json').write_text(json.dumps(descriptor,indent=2)+'\n')
    status=dict(status='prepared'if complete else 'needs_repair',registered=False,data_copied=False,source_inventory=result['counts'],descriptor_written=complete,identity_or_permission_granted=False)
    (output/'preparation.json').write_text(json.dumps(status,indent=2)+'\n');return status


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('target','bundle','installation','bindings','data-root','output'):p.add_argument('--'+key,type=Path,required=True)
    p.add_argument('--member',required=True);p.add_argument('--service-port',type=int,default=8000);a=p.parse_args()
    result=prepare(target_path=a.target,bundle_path=a.bundle,installation_path=a.installation,bindings_path=a.bindings,member_id=a.member,data_root=a.data_root,output=a.output,service_port=a.service_port)
    print(json.dumps(result));return 0 if result['descriptor_written']else 2


if __name__=='__main__':raise SystemExit(main())
