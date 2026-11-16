import CryptoKit
import Foundation

/// Only non-secret connection and account projections enter this document.
/// SDK credentials are never returned by the WebKit bridge or sent to Manager.
@MainActor
final class ClientDataSourceStore {
    private final class WeakStore {
        weak var value: ClientDataSourceStore?
        init(_ value: ClientDataSourceStore) { self.value = value }
    }
    private static var stores: [String: WeakStore] = [:]

    static func deviceStore(for identity: LocalResearchIdentity) -> ClientDataSourceStore {
        let issuer = identity.issuer.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        let key = SHA256.hash(data: Data("\(issuer)\u{0}\(identity.subject)".utf8))
            .map { String(format: "%02x", $0) }.joined()
        if let store = stores[key]?.value { return store }
        stores = stores.filter { $0.value.value != nil }
        let store = ClientDataSourceStore(root: ClientDataSourcePaths.root
            .appendingPathComponent("principals", isDirectory: true)
            .appendingPathComponent(key, isDirectory: true))
        stores[key] = WeakStore(store)
        return store
    }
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
           let value = try? JSONDecoder().decode(ClientDataSourceDocument.self, from: data) {
            document = value
            invalidDocument = !value.isValid
        } else {
            invalidDocument = FileManager.default.fileExists(atPath: path.path)
            document = ClientDataSourceDocument()
        }
    }

    private func key(_ accountID: String) -> String { "data-source.connector." + accountID }

    private var connectorRoot: URL { root.appendingPathComponent("connectors", isDirectory: true) }

    private func readConnector(_ path: URL) throws -> (ClientExternalSource, Data) {
        guard ClientDataSourcePaths.isProtectedConfig(path) else {
            throw ClientDataSourceError.invalidConfiguration
        }
        let handle = try FileHandle(forReadingFrom: path)
        defer { try? handle.close() }
        let data = try handle.read(upToCount: 16385) ?? Data()
        return (try ClientExternalSource.decode(data), data)
    }

    private func connector(_ provider: String) throws -> (ClientExternalSource, Data) {
        guard provider.hasPrefix("external."), ClientExternalSource.identifier(provider) else {
            throw ClientDataSourceError.invalidRequest
        }
        let entry = try readConnector(connectorRoot.appendingPathComponent(provider + ".json"))
        guard entry.0.id == provider else { throw ClientDataSourceError.invalidConfiguration }
        return entry
    }

    func installConnector(from url: URL) throws -> [String: Any] {
        guard !invalidDocument, url.isFileURL, url.pathExtension.lowercased() == "json",
              try url.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey]).isRegularFile == true,
              try url.resourceValues(forKeys: [.isSymbolicLinkKey]).isSymbolicLink == false else {
            throw ClientDataSourceError.invalidRequest
        }
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        let data = try handle.read(upToCount: 16385) ?? Data()
        let manifest = try ClientExternalSource.decode(data)
        try FileManager.default.createDirectory(at: connectorRoot, withIntermediateDirectories: true,
                                                attributes: [.posixPermissions: 0o700])
        let path = connectorRoot.appendingPathComponent(manifest.id + ".json")
        if FileManager.default.fileExists(atPath: path.path) {
            guard try connector(manifest.id).1 == data else { throw ClientDataSourceError.invalidConfiguration }
            return try projection()
        }
        let entries = try FileManager.default.contentsOfDirectory(atPath: connectorRoot.path)
        guard entries.count < 32 else { throw ClientDataSourceError.invalidConfiguration }
        try data.write(to: path, options: [.withoutOverwriting])
        do {
            try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: path.path)
        } catch {
            try? FileManager.default.removeItem(at: path)
            throw error
        }
        return try projection()
    }

    func projection() throws -> [String: Any] {
        guard !invalidDocument else { throw ClientDataSourceError.invalidConfiguration }
        let data = try JSONEncoder().encode(document)
        var result = try JSONSerialization.jsonObject(with: data) as! [String: Any]
        result["success"] = true
        let entries = FileManager.default.fileExists(atPath: connectorRoot.path)
            ? try FileManager.default.contentsOfDirectory(atPath: connectorRoot.path).sorted() : []
        guard entries.count <= 32 else { throw ClientDataSourceError.invalidConfiguration }
        var registered: [String: (ClientExternalSource, Data)] = [:]
        var presets: [[String: Any]] = []
        for filename in entries where filename.hasPrefix("external.") && filename.hasSuffix(".json") {
            let provider = String(filename.dropLast(5))
            let entry = try connector(provider)
            registered[provider] = entry
            presets.append(entry.0.preset)
        }
        result["presets"] = presets
        result["bundle_installations"] = try document.connections.flatMap { source in
            try source.accounts.map { account in
                guard let (manifest, bytes) = registered[source.provider] else {
                    throw ClientDataSourceError.invalidConfiguration
                }
                return try manifest.installation(deviceID: document.deviceID, source: source, account: account, bytes: bytes)
            }
        }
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

    func save(_ body: [String: Any]) throws -> [String: Any] {
        guard !invalidDocument else { throw ClientDataSourceError.invalidConfiguration }
        guard let provider = body["provider"] as? String else { throw ClientDataSourceError.invalidRequest }
        let manifest = try connector(provider).0
        let name = (body["name"] as? String ?? manifest.name).trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty, name.count <= 64,
              !name.unicodeScalars.contains(where: CharacterSet.controlCharacters.contains) else {
            throw ClientDataSourceError.invalidRequest
        }
        let suppliedID = body["id"] as? String
        guard suppliedID == nil || document.connections.contains(where: { $0.id == suppliedID }) else {
            throw ClientDataSourceError.invalidRequest
        }
        let id = suppliedID ?? UUID().uuidString.lowercased()
        guard !busy.contains(id) else { throw ClientDataSourceError.invalidRequest }
        let old = document.connections.first { $0.id == id }
        guard old?.provider == nil || old?.provider == provider else { throw ClientDataSourceError.invalidRequest }
        var credentials: [String: String] = [:]
        var accounts: [ClientBrokerAccount] = []
        let modes = body["modes"] as? [String] ?? []
        guard !modes.isEmpty, modes.count <= 2, Set(modes).count == modes.count else {
            throw ClientDataSourceError.invalidRequest
        }
        for raw in modes {
            guard let mode = ClientBrokerMode(rawValue: raw),
                  manifest.account_modes.contains(mode) else { throw ClientDataSourceError.invalidRequest }
            let accountID = id + "." + raw
            let values = body["credentials"] as? [String: [String: String]] ?? [:]
            var credential = values[raw] ?? [:]
            if credential.isEmpty, old?.accounts.contains(where: { $0.id == accountID }) == true,
               let saved = secretRead(key(accountID)), let data = saved.data(using: .utf8),
               let stored = try? JSONDecoder().decode([String: String].self, from: data) {
                credential = stored
            }
            guard Set(credential.keys) == Set(manifest.credential_fields.map(\.id)),
                  credential.values.allSatisfy({ !$0.isEmpty && $0.utf8.count <= 4096 }) else {
                throw ClientDataSourceError.invalidConfiguration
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
        next.connections.append(ClientDataSourceConnection(id: id, name: name, provider: provider, accounts: accounts))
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
              let account = document.connections[sourceIndex].accounts.first(where: { $0.id == accountID }) else {
            throw ClientDataSourceError.invalidRequest
        }
        let source = document.connections[sourceIndex]
        let sourceID = source.id
        guard busy.insert(sourceID).inserted else { throw ClientDataSourceError.invalidRequest }
        defer { busy.remove(sourceID) }
        let (manifest, _) = try connector(source.provider)
        let isPaperOperation = operation.hasPrefix("paper_")
        if isPaperOperation {
            guard account.mode == .paper, account.attached else { throw ClientDataSourceError.invalidRequest }
        }
        let paper = isPaperOperation ? try ClientPaperOrderRequest(operation: operation, body: body) : nil
        guard let secret = secretRead(key(accountID)), let data = secret.data(using: .utf8),
              let credential = try JSONSerialization.jsonObject(with: data) as? [String: String] else {
            throw ClientDataSourceError.missingCredential
        }
        let result = try await manifest.request(operation: operation, mode: account.mode, credential: credential,
                                                instrument: body["instrument"] as? String, paper: paper)
        return operation == "probe" ? try storeProbeResult(result, sourceID: sourceID, accountID: accountID) : result
    }

    private func storeProbeResult(_ result: [String: Any], sourceID: String,
                                  accountID: String) throws -> [String: Any] {
        guard let source = document.connections.firstIndex(where: { $0.id == sourceID }),
              let account = document.connections[source].accounts.firstIndex(where: { $0.id == accountID }) else {
            throw ClientDataSourceError.invalidConfiguration
        }
        var next = document
        next.connections[source].accounts[account].connection = result["connection"] as? String ?? "failed"
        next.connections[source].accounts[account].accountMask = result["account_mask"] as? String ?? ""
        next.connections[source].accounts[account].quotePermissions = result["quote_permissions"] as? [String] ?? []
        next.connections[source].accounts[account].checkedAt = result["checked_at"] as? Double
        next.connections[source].accounts[account].errorCode = result["code"] as? String
        try persist(next)
        return try projection()
    }
}
