import CryptoKit
import Foundation

/// A user-run connector reached through the device's loopback interface.
struct ClientExternalSource: Decodable {
    struct Field: Decodable {
        let id: String
        let label: String
        let secret: Bool
    }

    struct Member: Codable {
        let id: String
        let kind: String
        let data_type: String
        let frequency: String?
        let sampling_mode: String
        let delivery_mode: String
        let market_depth: String
    }

    let schema_version: Int
    let id: String
    let name: String
    let bundle_id: String
    let bundle_version: String
    let port: Int
    let account_modes: [ClientBrokerMode]
    let credential_fields: [Field]
    let members: [Member]
    let operations: [String]?

    static func identifier(_ value: String) -> Bool {
        !value.isEmpty && value.utf8.count <= 64 &&
        value.utf8.allSatisfy { byte in
            (48...57).contains(byte) || (65...90).contains(byte) ||
            (97...122).contains(byte) || [45, 46, 95].contains(byte)
        } && value != "." && value != ".."
    }

    static func decode(_ bytes: Data) throws -> Self {
        guard bytes.count <= 16384,
              let source = try? JSONDecoder().decode(Self.self, from: bytes),
              source.schema_version == 1, source.id.hasPrefix("external."),
              identifier(source.id), identifier(source.bundle_id), identifier(source.bundle_version),
              (1024...65535).contains(source.port),
              !source.name.isEmpty, source.name.count <= 64,
              !source.name.unicodeScalars.contains(where: CharacterSet.controlCharacters.contains),
              (1...2).contains(source.account_modes.count),
              Set(source.account_modes).count == source.account_modes.count,
              source.credential_fields.count <= 16,
              Set(source.credential_fields.map(\.id)).count == source.credential_fields.count,
              source.credential_fields.allSatisfy({ identifier($0.id) && (1...64).contains($0.label.count) }),
              (source.operations ?? []).allSatisfy({ ["quote", "account_snapshot"].contains($0) }),
              (source.operations ?? []).count <= 2,
              (1...32).contains(source.members.count),
              Set(source.members.map(\.id)).count == source.members.count,
              source.members.allSatisfy({ member in
                  [member.id, member.kind, member.data_type, member.sampling_mode,
                   member.delivery_mode, member.market_depth].allSatisfy(identifier) &&
                  (member.frequency.map(identifier) ?? true)
              }) else { throw ClientDataSourceError.invalidConfiguration }
        return source
    }

    var preset: [String: Any] {
        ["id": id, "name": name, "account_modes": account_modes.map(\.rawValue),
         "credential_fields": credential_fields.map { ["id": $0.id, "label": $0.label, "secret": $0.secret] },
         "operations": operations ?? []]
    }

    func installation(deviceID: String, source: ClientDataSourceConnection,
                      account: ClientBrokerAccount, bytes: Data) throws -> [String: Any] {
        let fingerprint = SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined()
        let projectedMembers = try JSONSerialization.jsonObject(with: JSONEncoder().encode(members))
        return [
            "bundle_id": bundle_id, "bundle_version": bundle_version,
            "bundle_fingerprint": "sha256:" + fingerprint,
            "installation_id": "client:\(deviceID):\(id):\(source.id):\(account.mode.rawValue)",
            "owner": "device:\(deviceID)", "device_id": deviceID, "source_id": source.id,
            "account_id": account.id, "account_mode": account.mode.rawValue,
            "execution_location": "client", "registered_node": false, "members": projectedMembers,
        ]
    }

    func request(operation: String, mode: ClientBrokerMode, credential: [String: String],
                 instrument: String?) async throws -> [String: Any] {
        guard operation == "probe" || operations?.contains(operation) == true else {
            throw ClientDataSourceError.invalidRequest
        }
        let config = URLSessionConfiguration.ephemeral
        config.connectionProxyDictionary = [:]
        config.httpShouldSetCookies = false
        config.timeoutIntervalForRequest = 8
        config.timeoutIntervalForResource = 12
        let session = URLSession(configuration: config, delegate: LocalConnectorNoRedirect(), delegateQueue: nil)
        defer { session.invalidateAndCancel() }

        // A fixed origin and route prevent a manifest from forwarding account credentials elsewhere.
        let url = URL(string: "http://127.0.0.1:\(port)/traderesearch/v1")!
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        var message: [String: Any] = ["operation": operation, "mode": mode.rawValue, "credential": credential]
        if operation == "quote" {
            guard let instrument, Self.identifier(instrument) else { throw ClientDataSourceError.invalidRequest }
            message["instrument"] = instrument
        }
        request.httpBody = try JSONSerialization.data(withJSONObject: message)
        guard (request.httpBody?.count ?? 0) <= 65536 else { throw ClientDataSourceError.invalidRequest }
        let (stream, response) = try await session.bytes(for: request)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else {
            throw ClientDataSourceError.runtimeUnavailable
        }
        var bytes = Data()
        for try await byte in stream {
            guard bytes.count < 16384 else { throw ClientDataSourceError.invalidConfiguration }
            bytes.append(byte)
        }
        guard let value = try JSONSerialization.jsonObject(with: bytes) as? [String: Any],
              value["mode"] as? String == mode.rawValue else {
            throw ClientDataSourceError.invalidConfiguration
        }
        // Never project a connector-supplied error, name, account number, or credential into the Web page.
        switch operation {
        case "probe":
            if let status = value["connection"] as? String, ["reachable", "failed"].contains(status) {
                return ["connection": status, "checked_at": Date().timeIntervalSince1970]
            }
        case "quote":
            if let received = value["received"] as? Bool { return ["received": received] }
        case "account_snapshot":
            if let orders = value["orders_sample"] as? Int, let positions = value["stock_positions"] as? Int,
               (0...50).contains(orders), (0...100000).contains(positions) {
                return ["orders_sample": orders, "stock_positions": positions]
            }
        default: break
        }
        throw ClientDataSourceError.invalidConfiguration
    }
}

private final class LocalConnectorNoRedirect: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}
