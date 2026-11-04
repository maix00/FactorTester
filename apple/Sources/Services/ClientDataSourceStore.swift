import Foundation

/// Only non-secret connection and account projections enter this document.
/// SDK credentials are never returned by the WebKit bridge or sent to Manager.
@MainActor
final class ClientDataSourceStore {
    static let shared = ClientDataSourceStore()
    private let root: URL
    private let secretRead: (String) -> String?
    private let secretSave: (String, String) throws -> Void
    private let secretDelete: (String) -> Void
    private var document: ClientDataSourceDocument
    private var invalidDocument = false
    private var busy = Set<String>()

    init(root: URL = ClientDataSourcePaths.root,
         read: @escaping (String) -> String? = { KeychainStore.read(account: $0) },
         save: @escaping (String, String) throws -> Void = { try KeychainStore.save($1, account: $0) },
         delete: @escaping (String) -> Void = { KeychainStore.delete(account: $0) }) {
        self.root = root; secretRead = read; secretSave = save; secretDelete = delete
        let path = root.appendingPathComponent("connections.json")
        let handle = try? FileHandle(forReadingFrom: path)
        let data = try? handle?.read(upToCount: 262145)
        try? handle?.close()
        if let data = data ?? nil, data.count <= 262144,
           let value = try? JSONDecoder().decode(ClientDataSourceDocument.self, from: data),
           value.isValid {
            document = value
        } else {
            invalidDocument = FileManager.default.fileExists(atPath: path.path)
            document = ClientDataSourceDocument()
        }
    }

    private func key(_ accountID: String) -> String { "data-source.tiger." + accountID }

    func projection() throws -> [String: Any] {
        guard !invalidDocument else { throw ClientDataSourceError.invalidConfiguration }
        let data = try JSONEncoder().encode(document)
        var result = try JSONSerialization.jsonObject(with: data) as! [String: Any]
        result["success"] = true
        result["presets"] = [["id": "tiger", "name": "Tiger Brokers"]]
        result["bundle_installations"] = try document.connections.flatMap { source in
            try source.accounts.map { account in
                try ClientTigerBundle.installation(deviceID: document.deviceID, source: source, account: account)
            }
        }
        result["runtime_available"] = FileManager.default.isExecutableFile(atPath: ClientDataSourcePaths.tigerRuntime.path)
        result["import_modes"] = ClientBrokerMode.allCases.filter {
            ClientDataSourcePaths.isProtectedConfig(ClientDataSourcePaths.protectedTigerConfig($0))
        }.map(\.rawValue)
        return result
    }

    private func persist(_ value: ClientDataSourceDocument) throws {
        guard !invalidDocument else { throw ClientDataSourceError.invalidConfiguration }
        guard value.isValid else { throw ClientDataSourceError.invalidRequest }
        let data = try JSONEncoder().encode(value)
        guard data.count <= 262144 else { throw ClientDataSourceError.invalidRequest }
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true,
                                                attributes: [.posixPermissions: 0o700])
        let path = root.appendingPathComponent("connections.json")
        try data.write(to: path, options: .atomic)
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: path.path)
        document = value
    }

    func save(_ body: [String: Any], importExisting: Bool = false) throws -> [String: Any] {
        guard !invalidDocument else { throw ClientDataSourceError.invalidConfiguration }
        let name = (body["name"] as? String ?? "Tiger Brokers").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty, name.count <= 64,
              !(name.unicodeScalars.contains { CharacterSet.controlCharacters.contains($0) }),
              (body["provider"] as? String ?? "tiger") == "tiger" else { throw ClientDataSourceError.invalidRequest }
        let suppliedID = body["id"] as? String
        guard suppliedID == nil || document.connections.contains(where: { $0.id == suppliedID }) else {
            throw ClientDataSourceError.invalidRequest
        }
        let id = suppliedID ?? UUID().uuidString.lowercased()
        guard !busy.contains(id) else { throw ClientDataSourceError.invalidRequest }
        let old = document.connections.first { $0.id == id }
        var credentials: [String: String] = [:]
        var accounts: [ClientBrokerAccount] = []
        let modes = body["modes"] as? [String] ?? []
        guard !modes.isEmpty, modes.count <= 2, Set(modes).count == modes.count else {
            throw ClientDataSourceError.invalidRequest
        }
        for raw in modes {
            guard let mode = ClientBrokerMode(rawValue: raw) else { throw ClientDataSourceError.invalidRequest }
            let accountID = id + "." + raw
            var credential: [String: String]
            if importExisting {
                let path = ClientDataSourcePaths.protectedTigerConfig(mode)
                guard ClientDataSourcePaths.isProtectedConfig(path) else { throw ClientDataSourceError.invalidConfiguration }
                credential = ["properties_path": path.path, "properties_sha256": try ClientDataSourcePaths.configFingerprint(path)]
            } else {
                let values = body["credentials"] as? [String: [String: String]] ?? [:]
                credential = values[raw] ?? [:]
                if credential.values.allSatisfy({ $0.isEmpty }), old?.accounts.contains(where: { $0.id == accountID }) == true,
                   let saved = secretRead(key(accountID)), let data = saved.data(using: .utf8),
                   let stored = try? JSONDecoder().decode([String: String].self, from: data) {
                    credential = stored
                } else {
                    guard Set(credential.keys) == ["tiger_id", "private_key", "account"],
                          credential.values.allSatisfy({ !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && $0.utf8.count <= 16384 }) else {
                        throw ClientDataSourceError.invalidConfiguration
                    }
                }
            }
            credentials[accountID] = String(data: try JSONEncoder().encode(credential), encoding: .utf8)!
            var account = old?.accounts.first { $0.id == accountID } ?? ClientBrokerAccount(id: accountID, mode: mode)
            let previous = secretRead(key(accountID)).flatMap { $0.data(using: .utf8) }.flatMap {
                try? JSONDecoder().decode([String: String].self, from: $0)
            }
            if previous != credential {
                guard !account.attached else { throw ClientDataSourceError.accountAttached }
                account.credentialRevision += 1
                account.connection = "not_checked"; account.quotePermissions = []; account.errorCode = nil; account.accountMask = ""
            }
            accounts.append(account)
        }
        let removed = (old?.accounts ?? []).filter { previous in !accounts.contains { $0.id == previous.id } }
        guard !removed.contains(where: \.attached) else { throw ClientDataSourceError.accountAttached }
        var next = document
        next.connections.removeAll { $0.id == id }
        next.connections.append(ClientDataSourceConnection(id: id, name: name, accounts: accounts))
        let previous = Dictionary(uniqueKeysWithValues: credentials.keys.map { ($0, secretRead(key($0))) })
        do {
            for (account, value) in credentials { try secretSave(key(account), value) }
            try persist(next)
        } catch {
            for account in credentials.keys {
                if let value = previous[account] ?? nil { try? secretSave(key(account), value) }
                else { secretDelete(key(account)) }
            }
            throw error
        }
        for account in removed { secretDelete(key(account.id)) }
        return try projection()
    }

    func setAttached(accountID: String, attached: Bool) throws -> [String: Any] {
        try setAttached(accountIDs: [accountID], attached: attached)
    }

    func setAttached(accountIDs: [String], attached: Bool) throws -> [String: Any] {
        var next = document
        let requested = Set(accountIDs)
        let known = Set(next.connections.flatMap { $0.accounts.map(\.id) })
        guard !requested.isEmpty, requested.count == accountIDs.count, requested.count <= 64,
              requested.isSubset(of: known) else {
            throw ClientDataSourceError.invalidRequest
        }
        for i in next.connections.indices {
            for j in next.connections[i].accounts.indices where requested.contains(next.connections[i].accounts[j].id) {
                next.connections[i].accounts[j].attached = attached
            }
        }
        try persist(next); return try projection()
    }

    func remove(id: String) throws -> [String: Any] {
        guard !busy.contains(id), let value = document.connections.first(where: { $0.id == id }),
              !value.accounts.contains(where: \.attached) else { throw ClientDataSourceError.accountAttached }
        var next = document; next.connections.removeAll { $0.id == id }; try persist(next)
        for account in value.accounts { secretDelete(key(account.id)) }
        return try projection()
    }

    func requestAccount(_ body: [String: Any], operation: String) async throws -> [String: Any] {
        guard let accountID = body["account_id"] as? String,
              let sourceIndex = document.connections.firstIndex(where: { $0.accounts.contains { $0.id == accountID } }),
              let account = document.connections[sourceIndex].accounts.first(where: { $0.id == accountID }),
              let script = Bundle.main.url(forResource: "TigerDataSourceProbe", withExtension: "py"),
              FileManager.default.isExecutableFile(atPath: ClientDataSourcePaths.tigerRuntime.path) else {
            throw ClientDataSourceError.runtimeUnavailable
        }
        let sourceID = document.connections[sourceIndex].id
        guard !busy.contains(sourceID) else { throw ClientDataSourceError.invalidRequest }
        busy.insert(sourceID); defer { busy.remove(sourceID) }
        let kind = body["kind"] as? String ?? "stock", market = body["market"] as? String ?? "HK"
        guard ["stock", "future"].contains(kind), market.utf8.count <= 12,
              !market.isEmpty, market.allSatisfy({ $0.isASCII && ($0.isUppercase || $0.isNumber) }) else {
            throw ClientDataSourceError.invalidRequest
        }
        let cache = root.appendingPathComponent("catalogs/\(sourceID)/\(account.mode.rawValue)-\(account.credentialRevision)/\(kind)-\(market)/catalog.sqlite")
        var request: [String: Any] = ["operation": operation, "mode": account.mode.rawValue,
            "cache_path": cache.path, "kind": kind, "market": market,
            "cache_root": root.appendingPathComponent("catalogs", isDirectory: true).path,
            "page": body["page"] as? Int ?? 1, "limit": [20,50].contains(body["limit"] as? Int ?? 50) ? (body["limit"] as? Int ?? 50) : 50, "query": body["query"] as? String ?? ""]
        if let product = body["product_ref"] as? String, product.utf8.count <= 512 { request["product_ref"] = product }
        if operation != "catalog_page" {
            guard let secret = secretRead(key(accountID)), let data = secret.data(using: .utf8),
                  let credential = try JSONSerialization.jsonObject(with: data) as? [String: String] else {
                throw ClientDataSourceError.missingCredential
            }
            request["credential"] = credential
        }
        guard try JSONSerialization.data(withJSONObject: request).count <= 65536 else { throw ClientDataSourceError.invalidRequest }
        let result = try await ReleaseCommand.runObject(["-I", script.path],
            executable: ClientDataSourcePaths.tigerRuntime.path, stdinJSON: request, timeout: .seconds(25))
        if operation == "probe", let currentSource = document.connections.firstIndex(where: { $0.id == sourceID }),
           let currentAccount = document.connections[currentSource].accounts.firstIndex(where: { $0.id == accountID }) {
            var next = document
            next.connections[currentSource].accounts[currentAccount].connection = result["connection"] as? String ?? "failed"
            next.connections[currentSource].accounts[currentAccount].accountMask = result["account_mask"] as? String ?? ""
            next.connections[currentSource].accounts[currentAccount].quotePermissions = result["quote_permissions"] as? [String] ?? []
            next.connections[currentSource].accounts[currentAccount].checkedAt = result["checked_at"] as? Double
            next.connections[currentSource].accounts[currentAccount].errorCode = result["code"] as? String
            try persist(next)
            return try projection()
        }
        guard let currentSource = document.connections.first(where: { $0.id == sourceID }) else {
            throw ClientDataSourceError.invalidConfiguration
        }
        guard let currentAccount = currentSource.accounts.first(where: { $0.id == accountID }) else {
            throw ClientDataSourceError.invalidConfiguration
        }
        var projected = result
        let installation = try ClientTigerBundle.installation(
            deviceID: document.deviceID, source: currentSource, account: currentAccount)
        projected["bundle_installation"] = installation
        if operation == "catalog_page", var products = projected["products"] as? [[String: Any]] {
            products = products.map { row in
                var item = row
                let productRef = String(row["source_product_ref"] as? String ?? row["product_ref"] as? String ?? "")
                item["source_ids"] = [sourceID]
                item["source_bindings"] = [ClientTigerBundle.sourceBinding(
                    sourceID: sourceID, memberID: ClientTigerBundle.catalogMemberID,
                    productRef: productRef, installation: installation)]
                return item
            }
            projected["products"] = products
        } else if operation == "quote_probe",
                  let productRef = body["product_ref"] as? String {
            projected["source_binding"] = ClientTigerBundle.sourceBinding(
                sourceID: sourceID, memberID: ClientTigerBundle.quoteMemberID,
                productRef: productRef, installation: installation)
        }
        return projected
    }
}
