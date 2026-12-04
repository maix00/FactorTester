"""Source catalog projection: identity, parent edges and taxonomies stay separate."""
from __future__ import annotations


def product_catalog(identities: list[dict], relations: list[dict]) -> dict:
    products = {}
    for row in identities:
        ref = row.get('product_ref')
        if not isinstance(ref, str) or not ref or ref in products or not row.get('source_ref'):
            raise ValueError('unique source-proven product identity required')
        products[ref] = dict(row)
    edges = []
    for ref, row in products.items():
        parent = row.get('parent_product_ref')
        if not parent:
            continue
        if parent not in products or parent == ref:
            raise ValueError('parent must be a distinct declared product')
        status = row.get('parent_relation_status')
        if not status:
            raise ValueError('parent relation evidence status required')
        edges.append({'child_ref': ref, 'parent_ref': parent, 'status': status,
                      'source_ref': row['source_ref']})
        visited = {ref}
        cursor = parent
        while cursor:
            if cursor in visited:
                raise ValueError('cyclic product relationship')
            visited.add(cursor)
            cursor = products[cursor].get('parent_product_ref')
            if cursor and cursor not in products:
                raise ValueError('undeclared ancestor')
    classifications = []
    for row in relations:
        if row.get('product_ref') not in products:
            raise ValueError('relation product is not declared')
        if row.get('relation_kind') == 'classification':
            if not all(row.get(key) for key in ('taxonomy_id', 'taxonomy_version',
                                               'category_id', 'rule_version', 'source_ref')):
                raise ValueError('versioned classification evidence required')
            classifications.append(dict(row))
    return {'products': list(products.values()), 'parent_relations': edges,
            'classifications': classifications,
            'other_relations': [dict(r) for r in relations if r.get('relation_kind') != 'classification']}


def read_catalog(bundle, installation, reader, *, snapshot_id, content_revision,
                 identity_members, relation_members=(), max_rows=10_000):
    """Project one installed source snapshot for browsing, never PIT qualification.

    Source IDs and unverified statuses remain intact; installation provenance
    distinguishes the same product offered by another node or data-source Bundle.
    """
    from dataclasses import asdict
    from traderesearch_data.bundles import bundle_content_fingerprint
    from .columns import digest

    if (installation.bundle_id, installation.bundle_version, installation.bundle_fingerprint) != (
            bundle.bundle_id, bundle.version, bundle_content_fingerprint(bundle)):
        raise ValueError('installed Bundle identity changed')
    identities, relations, receipts = [], [], []
    if not identity_members or len(set((*identity_members, *relation_members))) != len(identity_members) + len(relation_members):
        raise ValueError('distinct explicit catalog members required')
    for member_id in (*identity_members, *relation_members):
        member = next((m for m in bundle.members if m.id == member_id), None)
        expected_kind = 'instrument_definitions' if member_id in identity_members else 'historical_rules'
        if member is None or member.kind != expected_kind:
            raise ValueError('catalog member kind mismatch')
        result = reader.read(member_id, mode='observed_retrospective')
        rows, receipt = result['rows'], result['read_receipt']
        if (receipt.get('member_id'), receipt.get('mode'), receipt.get('snapshot_id'),
            receipt.get('content_revision'), receipt.get('rows'), receipt.get('normalized_rows_sha256')) != (
                member_id, 'observed_retrospective', snapshot_id, content_revision, len(rows), digest(rows)):
            raise ValueError('catalog source receipt mismatch')
        if len(identities) + len(relations) + len(rows) > max_rows:
            raise ValueError('catalog row budget exceeded')
        (identities if member_id in identity_members else relations).extend(rows)
        receipts.append(receipt)
    return {**product_catalog(identities, relations), 'installation': asdict(installation),
            'snapshot_id': snapshot_id, 'content_revision': content_revision,
            'source_receipts': receipts, 'historical_availability_claimed': False}
