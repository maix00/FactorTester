import Foundation

// Standalone model test: never touches the user's Keychain or broker SDK.
enum KeychainStore {
    static func read(account: String) -> String? { fatalError("user Keychain accessed") }
    static func save(_ value: String, account: String) throws { fatalError("user Keychain accessed") }
    static func delete(account: String) { fatalError("user Keychain accessed") }
}
enum L10n {
    static func text(_ key: String) -> String { key }
}
@main
struct SourceStoreChecks {
    @MainActor
    static func main() throws {
        let root = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        var secrets: [String: String] = [:]
        let store = ClientDataSourceStore(root: root, read: { secrets[$0] },
            save: { secrets[$0] = $1 }, delete: { secrets.removeValue(forKey: $0) })
        let provider = "external.fixture"
        let bundleID = "fixture-bundle"
        let manifest = root.deletingLastPathComponent().appendingPathComponent("fixture-connector.json")
        try Data("""
        {
          "schema_version": 1, "id": "\(provider)", "name": "Fixture connector",
          "bundle_id": "\(bundleID)", "bundle_version": "1.0", "port": 9900,
          "account_modes": ["paper", "live"],
          "credential_fields": [
            {"id": "account", "label": "Account", "secret": false},
            {"id": "private_key", "label": "Key", "secret": true}
          ],
          "members": [
            {"id": "quotes", "kind": "market", "data_type": "quote",
             "sampling_mode": "tick", "delivery_mode": "snapshot", "market_depth": "l1"}
          ]
        }
        """.utf8).write(to: manifest)
        _ = try store.installConnector(from: manifest)
        let credential = ["private_key": "fixture-private-key", "account": "fixture-account-number"]
        let result = try store.save(["provider": provider, "name": "Fixture", "modes": ["paper", "live"],
                                     "credentials": ["paper": credential, "live": credential]])
        let connection = (result["connections"] as! [[String: Any]])[0]
        let id = connection["id"] as! String
        let accounts = connection["accounts"] as! [[String: Any]]
        let ids = accounts.map { $0["id"] as! String }
        precondition(ids.count == 2 && Set(ids).count == 2 && secrets.count == 2)
        let bundles = result["bundle_installations"] as! [[String: Any]]
        precondition(bundles.count == 2)
        precondition(Set(bundles.compactMap { $0["installation_id"] as? String }).count == 2)
        precondition(Set(bundles.compactMap { $0["bundle_id"] as? String }) == [bundleID])
        precondition(Set(bundles.compactMap { $0["account_mode"] as? String }) == ["paper", "live"])
        precondition(bundles.allSatisfy { $0["execution_location"] as? String == "client"
            && $0["registered_node"] as? Bool == false && $0["node_id"] == nil })
        precondition(bundles.allSatisfy {
            ($0["members"] as? [[String: Any]])?.map { $0["id"] as? String } == ["quotes"]
        })
        precondition(Set(bundles.compactMap { $0["account_id"] as? String }) == Set(ids))
        let path = root.appendingPathComponent("connections.json")
        let raw = try String(contentsOf: path, encoding: .utf8)
        for value in credential.values { precondition(!raw.contains(value)) }
        let publicData = try JSONSerialization.data(withJSONObject: result)
        precondition(!String(data: publicData, encoding: .utf8)!.contains("fixture-private-key"))
        _ = try store.setAttached(accountIDs: ids, attached: true)
        do { _ = try store.setAttached(accountIDs: [ids[0], "unknown-account"], attached: false); fatalError("unknown account accepted") }
        catch ClientDataSourceError.invalidRequest {}
        var current = (try store.projection()["connections"] as! [[String: Any]])[0]
        precondition((current["accounts"] as! [[String: Any]]).allSatisfy { $0["attached"] as? Bool == true })
        do { _ = try store.remove(id: id); fatalError("attached source removed") }
        catch ClientDataSourceError.accountAttached {}
        var changed = credential; changed["account"] = "different-fixture-account"
        do { _ = try store.save(["id": id, "provider": provider, "name": "Fixture", "modes": ["paper", "live"],
                                "credentials": ["paper": changed, "live": credential]]); fatalError("attached account changed") }
        catch ClientDataSourceError.accountAttached {}
        _ = try store.setAttached(accountIDs: ids, attached: false)
        _ = try store.save(["id": id, "provider": provider, "name": "Renamed", "modes": ["paper", "live"],
                            "credentials": ["paper": changed, "live": credential]])
        current = (try store.projection()["connections"] as! [[String: Any]])[0]
        let latest = current["accounts"] as! [[String: Any]]
        precondition((latest[0]["credentialRevision"] as! Int) > (accounts[0]["credentialRevision"] as! Int))
        _ = try store.remove(id: id)
        precondition(secrets.isEmpty)
        // A corrupt existing document is preserved, never silently replaced.
        try Data("corrupt-document".utf8).write(to: path)
        let broken = ClientDataSourceStore(root: root, read: { _ in nil }, save: { _, _ in fatalError("unexpected write") }, delete: { _ in })
        do { _ = try broken.projection(); fatalError("corrupt document ignored") }
        catch ClientDataSourceError.invalidConfiguration {}
        let preserved = try String(contentsOf: path, encoding: .utf8)
        precondition(preserved == "corrupt-document")
        print("PASS: client source credentials isolated; paper/live atomic; corrupt metadata preserved")
    }
}
