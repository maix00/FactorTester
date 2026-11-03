"""Review one installed member's explicit product bindings, without activation."""
from __future__ import annotations

import argparse
import importlib
import json
from pathlib import Path

from traderesearch_data.bundles import ProductBinding, bundle_content_fingerprint, parse_bundle_manifest
from traderesearch_data.execution import BundleInstallation


def _json(path, limit=1024 * 1024):
    with Path(path).open('rb') as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('inventory input exceeds byte budget')
    def unique(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('duplicate JSON key')
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=unique)


def review(*, bundle_path, installation_path, bindings_path, member_id, data_root):
    bundle = parse_bundle_manifest(_json(bundle_path))
    installation = BundleInstallation(**_json(installation_path))
    if (installation.bundle_id != bundle.bundle_id or installation.bundle_version != bundle.version
            or installation.bundle_fingerprint != bundle_content_fingerprint(bundle)):
        raise ValueError('installation differs from installed Bundle metadata')
    raw = _json(bindings_path)
    if not isinstance(raw, list) or not 1 <= len(raw) <= 64:
        raise ValueError('inventory requires 1..64 explicit product bindings')
    bindings = tuple(ProductBinding(**item) for item in raw)
    if any(item.member_id != member_id for item in bindings):
        raise ValueError('bindings must belong to the selected member')
    member = next(item for item in bundle.members if item.id == member_id)
    entrypoint = dict(member.integrations).get('execution_inventory')
    if not entrypoint:
        raise ValueError('member has no source-owned execution inventory')
    module, symbol = entrypoint.split(':')
    # Only an explicit operator command activates this installed integration.
    # Directory discovery and Manager requests never call this function.
    probe = getattr(importlib.import_module(module), symbol)
    return probe(bundle=bundle, installation=installation, bindings=bindings,
                 data_root=Path(data_root))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('bundle', 'installation', 'bindings', 'data-root'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--member', required=True)
    args = parser.parse_args()
    try:
        result = review(bundle_path=args.bundle, installation_path=args.installation,
                        bindings_path=args.bindings, member_id=args.member,
                        data_root=args.data_root)
    except (OSError, ValueError, TypeError, StopIteration, AttributeError) as error:
        parser.exit(2, f'inventory rejected: {type(error).__name__}\n')
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if not any(row['state'] != 'candidate' for row in result['records']) else 2


if __name__ == '__main__':
    raise SystemExit(main())
