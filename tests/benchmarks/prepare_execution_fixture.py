"""Prepare fresh private localhost test files; never contacts a service."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import secrets
import sqlite3
import uuid


def export_product_metadata(source: Path, destination: Path) -> dict:
    """Copy two public product rows, never accounts, Jobs or factor source bytes."""
    with sqlite3.connect(Path(source).resolve().as_uri() + "?mode=ro", uri=True) as database:
        columns = list(database.execute("PRAGMA table_info(local_cnfutures_products)"))
        rows = database.execute('SELECT * FROM local_cnfutures_products WHERE _product_name IN (?,?)',
                                ("T.CFE", "TL.CFE")).fetchall()
    names = [column[1] for column in columns]
    if not names or len(rows) != 2 or {row[names.index("_product_name")] for row in rows} != {"T.CFE", "TL.CFE"}:
        raise ValueError("exact T/TL public product metadata is required")
    if any(column[2].upper() not in {"", "TEXT", "INTEGER", "REAL", "BLOB", "NUMERIC"} for column in columns):
        raise ValueError("unsupported product metadata column type")
    definition = ",".join('"' + column[1].replace('"', '""') + '" ' + column[2] for column in columns)
    with Path(destination).open("xb"):
        Path(destination).chmod(0o600)
    from tools.data.sqlite.factor_source_store import _ensure_schema
    with sqlite3.connect(destination) as database:
        database.execute("CREATE TABLE local_cnfutures_products (" + definition + ")")
        database.executemany("INSERT INTO local_cnfutures_products VALUES (" + ",".join("?" for _ in names) + ")", rows)
        _ensure_schema(database)  # Empty schema for transient diagnostic factors.
    return {"products": 2, "factor_source_rows": 0, "accounts_or_jobs_copied": False,
            "bytes": Path(destination).stat().st_size}


def prepare(root: Path) -> dict:
    root = Path(root)
    root.mkdir(mode=0o700, parents=False, exist_ok=False)
    fixture_id = uuid.uuid4().hex[:12]
    realm = "tr443-" + fixture_id
    subject = str(uuid.uuid4())
    resource_secret, lookup_secret, couch_password = (secrets.token_urlsafe(32) for _ in range(3))
    resource, lookup = "report-store", "owner-lookup"
    clients = [{"clientId": name, "secret": secret, "enabled": True,
                "protocol": "openid-connect", "publicClient": False,
                "serviceAccountsEnabled": True, "standardFlowEnabled": False,
                "directAccessGrantsEnabled": False,
                "authorizationServicesEnabled": name == resource}
               for name, secret in [(resource, resource_secret), (lookup, lookup_secret)]]
    realm_value = {
        "realm": realm, "enabled": True, "sslRequired": "none", "registrationAllowed": False,
        "clients": clients,
        "users": [
            {"id": subject, "username": "alice", "enabled": True,
             "attributes": {"legacy_username": ["alice"], "tr_identity_id": [str(uuid.uuid4())]}},
            {"username": "service-account-report-store", "enabled": True,
             "serviceAccountClientId": resource, "clientRoles": {resource: ["uma_protection"]}},
            {"username": "service-account-owner-lookup", "enabled": True,
             "serviceAccountClientId": lookup,
             "clientRoles": {"realm-management": ["view-users", "query-users"]}},
        ],
    }
    credentials = {"username": "tr-fixture", "password": couch_password, "identity": {
        "issuer": f"http://127.0.0.1:18099/realms/{realm}", "owner_subject": subject,
        "client_id": resource, "client_secret_file": "/fixture/report-store.secret",
        "admin_client_id": lookup, "admin_client_secret_file": "/fixture/owner-lookup.secret",
    }}
    values = {"realm.json": json.dumps(realm_value), "credentials.json": json.dumps(credentials),
              "report-store.secret": resource_secret, "owner-lookup.secret": lookup_secret,
              "couch.env": f"COUCHDB_USER=tr-fixture\nCOUCHDB_PASSWORD={couch_password}\n",
              "keycloak.env": "KC_BOOTSTRAP_ADMIN_USERNAME=tr-fixture\nKC_BOOTSTRAP_ADMIN_PASSWORD=" + secrets.token_urlsafe(32) + "\n",
              "runtime.settings": json.dumps({"data_dir": "/data", "sqlite_db_path": "/acceptance/metadata.sqlite"}),
              "fixture.json": json.dumps({"fixture_id": fixture_id, "realm": realm,
                                         "production": False, "services_started": False})}
    for name, value in values.items():
        with (root / name).open("x") as file:
            (root / name).chmod(0o600)
            file.write(value + ("" if value.endswith("\n") else "\n"))
    return {"fixture_id": fixture_id, "realm": realm, "files": sorted(values),
            "services_started": False, "secrets_printed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--metadata-source", type=Path)
    args = parser.parse_args()
    result = prepare(args.root)
    if args.metadata_source:
        result["metadata"] = export_product_metadata(args.metadata_source, args.root / "metadata.sqlite")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
