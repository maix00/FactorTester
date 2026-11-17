"""Freeze the stored T/TL paper-duration family chain without rewriting its source.

Read-only historical SQLite source snapshot; output is an isolated RunSpec input,
not a registry write and not a claim to preserve an older factor:v2 identity.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
from server.services.factor_inputs.resolver import _resolve_frozen_factor
from tools.factors.source_loading import load_factor_family_from_source
from server.services.factor_inputs.rows import (
    normalize_factor_param_row,
    factor_param_value_storage,
)
from tools.factors.factor_param_resolution import factor_param_resolver_scope
from tools.factors.formula_identity import freeze_factor_identity


def freeze(
    database: Path, window: str, *, deviation_family: str = "TsDurDev",
    job: dict | None = None, verified_source_dir: Path | None = None,
):
    if (job is None) != (verified_source_dir is None):
        raise ValueError("historical Job and verified source directory must be supplied together")
    pinned = {} if job is None else verified_job_sources(job, verified_source_dir)
    if deviation_family not in {"TsDurDev","TsDurDevDayScope"}:
        raise ValueError("unsupported duration deviation family")
    records=[];sources={}
    with sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True) as connection:
        def build(name,params):
            if name in pinned:
                source = pinned[name]
            else:
                rows = connection.execute(
                    "select source_code from factor_family_sources where factor_id=?", (name,),
                ).fetchall()
                if len(rows) != 1:
                    raise ValueError(f"expected one unambiguous stored source for {name}")
                source = rows[0][0]
            sources[name] = hashlib.sha256(source.encode()).hexdigest()
            cls,_=load_factor_family_from_source(source,name)
            if cls is None:raise ValueError(f'could not load stored source {name}')
            family=cls();normalized=normalize_factor_param_row(family,params)
            refs={r['ref']:r for r in records}
            with factor_param_resolver_scope(lambda value:_resolve_frozen_factor(value,username='alice',frozen_by_ref=refs)):
                factor=family.get_factor(**normalized)
            expr=getattr(factor,'_source_expr',None) or factor.expr
            record=freeze_factor_identity(owner_ref='principal:alice',family_alias=name,factor_alias=str(factor.alias),
                family_formula_fingerprint=family.expr.semantic_fingerprint(),self_formula_fingerprint=expr.semantic_fingerprint(),
                params={p.alias:factor_param_value_storage(p,normalized.get(p.alias)) for p in family.params})
            record.update(source_kind='transient',source_code=source,temporary=True)
            records.append(record);return record
        threshold=build('SgChgPct',{'P':'CA','B':1,'N':'250d','M':.6,'$F':'30m'})
        duration=build('SgChgDurDay',{'P':'CA','Th':threshold,'$F':'30m'})
        deviation_params={'Dur':duration,'V':'C','$F':'30m'}
        if deviation_family=='TsDurDev':deviation_params['N']='1d'
        deviation=build(deviation_family,deviation_params)
        signal=build('TsHistCmp',{'X':deviation,'N':window,'$F':'30m'})
    payload = dict(factors=records,signal_ref=signal['ref'],source_sha256=sources,
        provenance='read-only historical source snapshot; unchanged family sources, freshly frozen identities',
        parameters=dict(window=window,deviation_family=deviation_family,deviation_window='1d' if deviation_family=='TsDurDev' else None,threshold_history='250d',quantile=.6,lag=1,signal_frequency='30m'))
    if job is not None:
        originals = job["job_spec"]["factors"]
        compiled = {row["identity"]["family_alias"]: row for row in records}
        if set(pinned) != {deviation_family, "TsHistCmp"}:
            raise ValueError("historical Job pins do not match the requested deviation family and signal")
        references = {}
        for old in originals:
            family = old["identity"]["family_alias"]
            new = compiled.get(family)
            if new is None or old["alias"] != new["alias"]:
                raise ValueError(f"historical Job alias differs from the diagnostic parameters: {family}")
            references[old["ref"]] = new["ref"]
        payload["historical_source_evidence"] = {
            "job_id": job["job_id"], "run_spec_hash": job["run_spec_hash"],
            "source_revision": job["source_revision"],
            "verified_source_sha256": {name: sources[name] for name in pinned},
            "unpinned_dependency_source_sha256": {name: digest for name, digest in sources.items() if name not in pinned},
            "diagnostic_factor_refs": references,
        }
    return payload


def verified_job_sources(job: dict, directory: Path) -> dict[str, str]:
    """Use only bytes matching the Job's frozen source-policy hash and size."""
    sources = {}
    top_level = {row["identity"]["family_alias"] for row in job["job_spec"]["factors"]}
    for source in job["factor_source_policy"]["files"]:
        name = source["factor_id"]
        if not name.isidentifier() or name in sources:
            raise ValueError("historical Job has invalid or duplicate factor source names")
        body = (directory / f"{name}.py").read_bytes()
        if (len(body) != source["source_bytes"]
                or hashlib.sha256(body).hexdigest() != source["source_sha256"]):
            raise ValueError(f"historical Job source bytes do not match: {name}")
        sources[name] = body.decode("utf-8")
    if not top_level or top_level != sources.keys():
        raise ValueError("historical Job does not pin every top-level factor source")
    return sources



def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--database',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path);parser.add_argument('--window',default='20d')
    parser.add_argument('--deviation-family',choices=['TsDurDev','TsDurDevDayScope'],default='TsDurDev',
                        help='corrected report uses TsDurDev(N=1d); DayScope is a separate diagnostic variant')
    parser.add_argument("--historical-job", type=Path)
    parser.add_argument("--verified-source-dir", type=Path)
    args = parser.parse_args()
    job = json.loads(args.historical_job.read_text()) if args.historical_job else None
    if job is not None:
        job = job.get("job", job)
    payload = freeze(
        args.database, args.window, deviation_family=args.deviation_family,
        job=job, verified_source_dir=args.verified_source_dir,
    )
    with args.output.open('x') as handle:json.dump(payload,handle,indent=2)
    print(payload['signal_ref'])

if __name__=='__main__':main()
