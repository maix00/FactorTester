import Foundation
import CryptoKit

enum ClientBrokerMode: String, Codable, CaseIterable {
    case paper, live
}

struct ClientBrokerAccount: Codable, Identifiable {
    var id: String
    var mode: ClientBrokerMode
    var attached = false
    var connection = "not_checked"
    var accountMask = ""
    var quotePermissions: [String] = []
    var checkedAt: Double?
    var errorCode: String?
    var credentialRevision = 1
}

struct ClientDataSourceConnection: Codable, Identifiable {
    var id: String
    var name: String
    var provider = "tiger"
    var accounts: [ClientBrokerAccount]
}

struct ClientDataSourceDocument: Codable {
    var schemaVersion = 1
    var deviceID = UUID().uuidString.lowercased()
    var connections: [ClientDataSourceConnection] = []
    var isValid: Bool {
        guard schemaVersion == 1, UUID(uuidString: deviceID) != nil, connections.count <= 32,
              Set(connections.map(\.id)).count == connections.count else { return false }
        return connections.allSatisfy { source in
            UUID(uuidString: source.id) != nil && source.provider == "tiger" && !source.name.isEmpty &&
            source.name.count <= 64 && (1...2).contains(source.accounts.count) &&
            Set(source.accounts.map(\.mode)).count == source.accounts.count && source.accounts.allSatisfy {
                $0.id == source.id + "." + $0.mode.rawValue && $0.credentialRevision > 0 && $0.quotePermissions.count <= 128
            }
        }
    }
}

enum ClientDataSourceError: Error {
    case invalidRequest, invalidConfiguration, accountAttached, missingCredential, runtimeUnavailable
}

/// A device-owned Tiger Bundle is projected from the selected account and the
/// packaged source contract. It is never registered as a Manager execution
/// node or persisted to a server catalog.
enum ClientTigerBundle {
    static let bundleID = "TigerOpenAPI"
    static let version = "1"
    static let catalogMemberID = "tiger.product_catalog"
    static let quoteMemberID = "tiger.quote_snapshot"

    static var members: [[String: Any]] {
        [
            ["id": catalogMemberID, "kind": "product_catalog", "data_type": "product_ref",
             "frequency": NSNull(), "sampling_mode": "paged", "delivery_mode": "request_response",
             "market_depth": "none"],
            ["id": quoteMemberID, "kind": "market_data", "data_type": "quote_snapshot",
             "frequency": NSNull(), "sampling_mode": "on_demand", "delivery_mode": "request_response",
             "market_depth": "level_1"],
        ]
    }

    static func fingerprint() throws -> String {
        let contract: [String: Any] = ["bundle_id": bundleID, "bundle_version": version,
                                       "provider": "tiger", "members": members]
        let data = try JSONSerialization.data(withJSONObject: contract, options: [.sortedKeys])
        return "sha256:" + SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }

    static func installation(deviceID: String, source: ClientDataSourceConnection,
                             account: ClientBrokerAccount) throws -> [String: Any] {
        [
            "bundle_id": bundleID,
            "bundle_version": version,
            "bundle_fingerprint": try fingerprint(),
            "installation_id": "client:\(deviceID):tiger:\(source.id):\(account.mode.rawValue)",
            "owner": "device:\(deviceID)",
            "device_id": deviceID,
            "source_id": source.id,
            "account_id": account.id,
            "account_mode": account.mode.rawValue,
            "execution_location": "client",
            "registered_node": false,
            "members": members,
        ]
    }

    static func sourceBinding(sourceID: String, memberID: String, productRef: String,
                              installation: [String: Any]) -> [String: Any] {
        ["source_id": sourceID, "member_id": memberID,
         "source_product_ref": productRef, "installation": installation]
    }
}

enum ClientDataSourcePaths {
    static var root: URL {
        FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/TradeResearch/source-connections", isDirectory: true)
    }
    static var tigerRuntime: URL {
        FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Documents/Brokers/Tiger/runtime/conda/bin/python")
    }
    static func protectedTigerConfig(_ mode: ClientBrokerMode) -> URL {
        FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".config/tigeropen/\(mode.rawValue).properties")
    }
    static func isProtectedConfig(_ url: URL) -> Bool {
        guard let info = try? FileManager.default.attributesOfItem(atPath: url.path),
              let permissions = info[.posixPermissions] as? NSNumber,
              let size = info[.size] as? NSNumber,
              info[.type] as? FileAttributeType == .typeRegular,
              permissions.intValue & 0o077 == 0, size.intValue <= 65536 else { return false }
        return true
    }
    static func configFingerprint(_ url: URL) throws -> String {
        guard isProtectedConfig(url) else { throw ClientDataSourceError.invalidConfiguration }
        let handle = try FileHandle(forReadingFrom: url); defer { try? handle.close() }
        let data = try handle.read(upToCount: 65537) ?? Data()
        guard data.count <= 65536 else { throw ClientDataSourceError.invalidConfiguration }
        return SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }
}
