"""Resolve trusted local snapshot installations; requests contain identities only.

A local installer places research-installation.json beside an installed bundle.json
under TR_SOURCE_BUNDLE_ROOT. Paths and import targets never come from HTTP/Job JSON.
This reuses BundleInstallation identity, not a second installation authority.
"""
from __future__ import annotations

from dataclasses import asdict
import importlib
import json
from pathlib import Path

from traderesearch_data.bundles import parse_bundle_manifest, bundle_content_fingerprint
from traderesearch_data.execution import BundleInstallation
from traderesearch_data.research.columns import ResearchColumn


def installations(owner):
    from sources import registry
    known = {bundle.bundle_id: bundle_content_fingerprint(bundle) for bundle in registry.installed_bundles()}
    paths = sorted(registry.BUNDLE_ROOT.glob('*/research-installation.json'))
    if len(paths) > 256:
        raise ValueError('research installation inventory budget exceeded')
    result = []
    seen = set()
    for path in paths:
        if path.stat().st_size > 65536:
            raise ValueError('research installation metadata budget exceeded')
        config = json.loads(path.read_text())
        if set(config)-{'tasks'} != {'installation', 'snapshot_id', 'content_revision', 'snapshot_root', 'reader_integration'}:
            raise ValueError('invalid local research installation configuration')
        installation = BundleInstallation(**config['installation'])
        if owner is not None and installation.owner != owner:
            continue
        bundle = parse_bundle_manifest(json.loads((path.parent / 'bundle.json').read_text()))
        if (installation.bundle_id != bundle.bundle_id or installation.bundle_version != bundle.version
                or installation.bundle_fingerprint != bundle_content_fingerprint(bundle)
                or known.get(bundle.bundle_id) != installation.bundle_fingerprint):
            raise ValueError('installed research Bundle metadata changed')
        identity = (installation.authority, installation.node_id, installation.installation_id)
        if identity in seen:
            raise ValueError('duplicate research installation identity')
        seen.add(identity)
        result.append((bundle, installation, config))
    return result


def _installed(selection: ResearchColumn, *, owner: str):
    if selection.installation.owner != owner:
        raise PermissionError('research installation is not owned by this principal')
    matches = [(bundle, installation, config) for bundle, installation, config in installations(owner)
               if installation == selection.installation]
    if len(matches) != 1:
        raise ValueError('research installation is not installed on this execution node')
    bundle, installation, config = matches[0]
    if (config['snapshot_id'], config['content_revision']) != (selection.snapshot_id, selection.content_revision):
        raise ValueError('installed research snapshot revision changed')
    member = next((m for m in bundle.members if m.id == selection.member_id), None)
    if member is None:
        raise ValueError('unknown installed research member')
    return bundle, member, config


def _capability(target):
    module, symbol = target.split(':', 1)
    factory = importlib.import_module(module)
    for part in symbol.split('.'):
        factory = getattr(factory, part)
    return factory


def describe_column(selection, *, owner):
    bundle, member, config = _installed(selection, owner=owner)
    target = dict(member.integrations).get('field_semantics')
    if target is None:
        return None
    semantics = _capability(target)()
    definition = semantics['members'][member.id][selection.column_key]
    if definition.get('source_column') != next(c.source_column for c in member.data_columns if c.key == selection.column_key):
        raise ValueError('column semantics and Bundle declaration differ')
    if definition.get('allowed_for_numeric_research') is not True:
        raise ValueError('source does not allow numeric research on this field')
    return {'semantics_version': semantics['semantics_version'], 'definition': definition}


def resolve(selection: ResearchColumn, *, owner: str):
    bundle, member, config = _installed(selection, owner=owner)
    target = dict(member.integrations).get(config['reader_integration'])
    if not target:
        raise ValueError('source does not declare the installed reader capability')
    return bundle, _capability(target)(Path(config['snapshot_root']))


def offers(owner):
    """Source-free metadata listing; no plugin import or row reading."""
    return [{'installation': asdict(installation), 'snapshot_id': config['snapshot_id'],
             'content_revision': config['content_revision'],
             'members': [{'id': member.id, 'data_type': member.data_type,
                          'columns': [asdict(column) for column in member.data_columns],
                          'products': [p.product_ref for p in bundle.product_bindings if p.member_id == member.id]}
                         for member in bundle.members if member.data_columns]}
            for bundle, installation, config in installations(owner)]
