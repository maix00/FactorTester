import json
import stat
import sqlite3
from pathlib import Path

import pytest

from tests.benchmarks.prepare_execution_fixture import export_product_metadata, prepare


def test_fixture_is_private_local_and_has_separate_publication_and_lookup_identities(tmp_path, capsys):
    root = tmp_path / "fixture"
    report = prepare(root)
    assert capsys.readouterr().out == ""
    assert report["services_started"] is False
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    assert all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in root.iterdir())
    credentials = json.loads((root / "credentials.json").read_text())
    realm = json.loads((root / "realm.json").read_text())
    identity = credentials["identity"]
    assert identity["issuer"] == f"http://127.0.0.1:18099/realms/{realm['realm']}"
    assert realm["users"][0]["id"] == identity["owner_subject"]
    assert identity["client_id"] != identity["admin_client_id"]
    assert identity["client_secret_file"] != identity["admin_client_secret_file"]
    for name in ("client_secret_file", "admin_client_secret_file"):
        assert (root / Path(identity[name]).name).is_file()
    clients = {c["clientId"]: c for c in realm["clients"]}
    assert clients[identity["client_id"]]["authorizationServicesEnabled"] is True
    assert all(c["directAccessGrantsEnabled"] is False for c in clients.values())
    assert realm["users"][2]["clientRoles"] == {"realm-management": ["view-users", "query-users"]}
    serialized_report = json.dumps(report)
    assert credentials["password"] not in serialized_report
    assert all(c["secret"] not in serialized_report for c in clients.values())


def test_fixture_does_not_overwrite_existing_files_and_uses_fresh_secrets(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    prepare(a)
    before = {p.name: p.read_bytes() for p in a.iterdir()}
    with pytest.raises(FileExistsError):
        prepare(a)
    assert {p.name: p.read_bytes() for p in a.iterdir()} == before
    prepare(b)
    assert (a / "report-store.secret").read_bytes() != (b / "report-store.secret").read_bytes()
    assert json.loads((a / "fixture.json").read_text())["realm"] != json.loads((b / "fixture.json").read_text())["realm"]


def test_metadata_export_copies_only_t_tl_and_empty_factor_schema(tmp_path):
    source, target = tmp_path / "source.sqlite", tmp_path / "fixture.sqlite"
    with sqlite3.connect(source) as database:
        database.execute("CREATE TABLE local_cnfutures_products (_product_name TEXT, multiplier INTEGER)")
        database.executemany("INSERT INTO local_cnfutures_products VALUES (?,?)", [("T.CFE", 10000), ("TL.CFE", 10000), ("RB.SHF", 10)])
        database.execute("CREATE TABLE accounts (private TEXT)")
        database.execute("INSERT INTO accounts VALUES ('must never be exported')")
    result = export_product_metadata(source, target)
    assert result["products"] == 2 and not result["accounts_or_jobs_copied"]
    with sqlite3.connect(target) as database:
        assert database.execute("SELECT _product_name FROM local_cnfutures_products ORDER BY 1").fetchall() == [("T.CFE",), ("TL.CFE",)]
        assert {row[0] for row in database.execute("SELECT name FROM sqlite_master WHERE type='table'")} == {
            "local_cnfutures_products", "factor_family_sources", "factor_family_source_metadata"}
        assert database.execute("SELECT count(*) FROM factor_family_sources").fetchone()[0] == 0
    with pytest.raises(FileExistsError):
        export_product_metadata(source, target)
