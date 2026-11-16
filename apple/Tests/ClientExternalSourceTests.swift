import Foundation
import XCTest
@testable import TradeResearch

@MainActor
final class ClientExternalSourceTests: XCTestCase {
    private let fixture = """
    {
        "schema_version": 1, "id": "external.fixture", "name": "Example",
        "bundle_id": "Example", "bundle_version": "1", "port": 18731,
        "account_modes": ["paper", "live"],
        "credential_fields": [{"id": "token", "label": "Token", "secret": true}],
        "members": [{"id": "quotes", "kind": "market_data", "data_type": "quote_snapshot",
                     "frequency": null, "sampling_mode": "on_demand",
                     "delivery_mode": "request_response", "market_depth": "level_1"}]
    }
    """

    func testInstallsSameConnectorForBothAccountModesWithoutProjectingSecrets() throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: directory) }
        let file = directory.appendingPathComponent("connector.json")
        try Data(fixture.utf8).write(to: file)
        let root = directory.appendingPathComponent("device")
        var secrets: [String: String] = [:]
        let store = ClientDataSourceStore(root: root, read: { secrets[$0] },
                                         save: { secrets[$0] = $1 }, delete: { secrets.removeValue(forKey: $0) })
        let registered = try store.installConnector(from: file)
        XCTAssertEqual((registered["presets"] as? [[String: Any]])?.first?["id"] as? String, "external.fixture")
        let result = try store.save([
            "provider": "external.fixture", "modes": ["paper", "live"],
            "credentials": ["paper": ["token": "paper-secret"], "live": ["token": "live-secret"]],
        ])
        let installations = try XCTUnwrap(result["bundle_installations"] as? [[String: Any]])
        XCTAssertEqual(installations.compactMap { $0["account_mode"] as? String }, ["paper", "live"])
        XCTAssertEqual(Set(installations.compactMap { $0["bundle_fingerprint"] as? String }).count, 1)
        XCTAssertEqual(Set(installations.compactMap { $0["installation_id"] as? String }).count, 2)
        let serialized = String(decoding: try JSONSerialization.data(withJSONObject: result), as: UTF8.self)
        XCTAssertFalse(serialized.contains("paper-secret"))
        XCTAssertFalse(serialized.contains("live-secret"))
        XCTAssertEqual(secrets.count, 2)
        XCTAssertThrowsError(try store.save(["provider": "unregistered", "modes": ["paper"]]))
    }

    func testPaperOrderAcceptsConnectorInstrumentAndPassesThroughDecimalPrice() throws {
        var body: [String: Any] = [
            "request_id": "6312d2bc-7479-4703-88f2-f94867aa2e87",
            "instrument": "rb-2601.SHF",
            "side": "BUY",
            "quantity": 250,
            "limit_price": "3256.12500",
        ]
        let order = try ClientPaperOrderRequest(operation: "paper_submit", body: body)
        XCTAssertEqual(order.parameters["instrument"] as? String, "rb-2601.SHF")
        XCTAssertEqual(order.parameters["quantity"] as? Int, 250)
        XCTAssertEqual(order.parameters["limit_price"] as? String, "3256.12500")
        body["instrument"] = "../invalid"
        XCTAssertThrowsError(try ClientPaperOrderRequest(operation: "paper_submit", body: body))
        body["instrument"] = "rb-2601.SHF"
        body["limit_price"] = "0.00000000"
        XCTAssertThrowsError(try ClientPaperOrderRequest(operation: "paper_submit", body: body))
    }

    func testRejectsReservedPortAndProviderTraversal() throws {
        XCTAssertThrowsError(try ClientExternalSource.decode(Data(fixture.replacingOccurrences(of: "18731", with: "80").utf8)))
        XCTAssertThrowsError(try ClientExternalSource.decode(Data(fixture.replacingOccurrences(of: "external.fixture", with: "external../other").utf8)))
    }
}
