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
