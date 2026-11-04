import Foundation
import XCTest
@testable import TradeResearch

/// Opt-in acceptance against the owner's protected paper configuration. Never
/// runs in ordinary test suites and never calls a trading/order endpoint.
@MainActor
final class ClientTigerRealAcceptanceTests: XCTestCase {
    func testPaperAccountUsesBundledTigerAdapterAndKeepsLocalBundleIdentity() async throws {
        guard ProcessInfo.processInfo.environment["TR_REAL_TIGER_ACCEPTANCE"] == "1" else {
            throw XCTSkip("Set TR_REAL_TIGER_ACCEPTANCE=1 for the explicit paper-only broker read.")
        }
        let config = ClientDataSourcePaths.protectedTigerConfig(.paper)
        guard ClientDataSourcePaths.isProtectedConfig(config) else {
            throw XCTSkip("A protected paper properties file is not available.")
        }

        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("tr-tiger-acceptance-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true,
                                               attributes: [.posixPermissions: 0o700])
        let store = ClientDataSourceStore(root: root)
        var sourceID: String?
        var accountID: String?
        var attached = false
        defer {
            if attached, let accountID { try? store.setAttached(accountID: accountID, attached: false) }
            if let sourceID { try? store.remove(id: sourceID) }
            try? FileManager.default.removeItem(at: root)
        }

        let saved = try store.save(["name": "Tiger paper acceptance", "provider": "tiger",
                                    "modes": ["paper"]], importExisting: true)
        let source = (saved["connections"] as! [[String: Any]])[0]
        sourceID = source["id"] as? String
        let account = (source["accounts"] as! [[String: Any]])[0]
        accountID = account["id"] as? String
        let id = try XCTUnwrap(accountID)
        _ = try store.setAttached(accountID: id, attached: true)
        attached = true

        let projected = saved["bundle_installations"] as! [[String: Any]]
        let installation = try XCTUnwrap(projected.first)
        XCTAssertEqual(installation["bundle_id"] as? String, ClientTigerBundle.bundleID)
        XCTAssertEqual(installation["account_mode"] as? String, "paper")
        XCTAssertEqual(installation["execution_location"] as? String, "client")
        XCTAssertEqual(installation["registered_node"] as? Bool, false)
        XCTAssertNil(installation["node_id"])

        let connection = try await store.requestAccount(["account_id": id], operation: "probe")
        let checked = (connection["connections"] as! [[String: Any]])[0]
        let checkedAccount = (checked["accounts"] as! [[String: Any]])[0]
        XCTAssertEqual(checkedAccount["connection"] as? String, "reachable")

        let refreshed = try await store.requestAccount(
            ["account_id": id, "kind": "stock", "market": "HK"], operation: "catalog_refresh")
        let count = try XCTUnwrap(refreshed["total"] as? Int)
        XCTAssertGreaterThan(count, 0)
        let page = try await store.requestAccount(
            ["account_id": id, "kind": "stock", "market": "HK", "query": "00700", "page": 1, "limit": 50],
            operation: "catalog_page")
        let products = page["products"] as! [[String: Any]]
        let product = try XCTUnwrap(products.first { $0["source_product_ref"] as? String == "00700" })
        let productBindings = product["source_bindings"] as! [[String: Any]]
        XCTAssertEqual(productBindings.first?["member_id"] as? String, ClientTigerBundle.catalogMemberID)
        XCTAssertEqual((productBindings.first?["installation"] as? [String: Any])?["installation_id"] as? String,
                       installation["installation_id"] as? String)

        let quote = try await store.requestAccount(
            ["account_id": id, "kind": "stock", "market": "HK",
             "product_ref": product["product_ref"] as! String], operation: "quote_probe")
        let quoteError = quote["code"] as? String ?? "missing_code"
        XCTAssertEqual(quote["status"] as? String, "ok", "quote probe returned \(quoteError)")
        XCTAssertEqual(quote["realtime_validated"] as? Bool, false)
        XCTAssertEqual((quote["source_binding"] as? [String: Any])?["member_id"] as? String,
                       ClientTigerBundle.quoteMemberID)
        print("TR_REAL_TIGER_ACCEPTANCE paper=reachable catalog_count=\(count) quote_status=\(quote["quote_status"] as? String ?? "unknown") bundle=\(ClientTigerBundle.bundleID) member_bindings=passed orders=none")
    }
}
