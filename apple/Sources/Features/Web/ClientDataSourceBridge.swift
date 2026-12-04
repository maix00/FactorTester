#if os(macOS)
import Foundation
import AppKit
import UniformTypeIdentifiers
import WebKit

@MainActor
final class ClientDataSourceBridge: NSObject, WKScriptMessageHandlerWithReply {
    nonisolated static let name = "tradeResearchDataSources"
    private weak var session: SessionStore?
    private let endpoint: URL
    private var identity: LocalResearchIdentity?
    private var store: ClientDataSourceStore?
    private var handshakeGeneration: UInt64 = 0

    init(session: SessionStore, endpoint: URL) {
        self.session = session; self.endpoint = endpoint
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        let origin = message.frameInfo.securityOrigin
        guard message.name == Self.name, message.frameInfo.isMainFrame,
              LocalResearchBridgeContract.sameOrigin(scheme: origin.protocol, host: origin.host, port: origin.port, endpoint: endpoint),
              ManagerConfig.shared.baseURL == endpoint,
              let body = message.body as? [String: Any], let action = body["action"] as? String,
              let bytes = try? JSONSerialization.data(withJSONObject: body), bytes.count <= 65536,
              let session else {
            replyHandler(["success": false, "code": "source_bridge_denied"], nil); return
        }
        if action == "capabilities" {
            handshakeGeneration &+= 1
            identity = nil
            store = nil
        }
        let handshake = handshakeGeneration
        Task { @MainActor [weak self] in
            guard let self, handshake == self.handshakeGeneration else {
                replyHandler(["success": false, "code": "source_session_changed"], nil)
                return
            }
            do {
                if action == "capabilities" {
                    if let webView = message.webView {
                        await WebSessionCookieSynchronizer.importManagerSession(from: webView, endpoint: self.endpoint)
                    }
                    guard await session.confirmWebIdentity(), handshake == self.handshakeGeneration,
                          ManagerConfig.shared.baseURL == self.endpoint,
                          let identity = session.user?.localResearchIdentity else {
                        replyHandler(["success": false, "code": "source_login_required"], nil); return
                    }
                    self.identity = identity
                    self.store = ClientDataSourceStore.deviceStore(for: identity)
                    replyHandler(["success": true, "schema_version": 1, "credential_store": "keychain",
                                  "install_connector": true], nil); return
                }
                guard let identity = self.identity, session.user?.localResearchIdentity == identity,
                      let store = self.store, ManagerConfig.shared.baseURL == self.endpoint else {
                    replyHandler(["success": false, "code": "source_session_changed"], nil); return
                }
                let result: [String: Any]
                switch action {
                case "list": result = try store.projection()
                case "install_connector":
                    let panel = NSOpenPanel()
                    panel.allowedContentTypes = [.json]
                    panel.canChooseDirectories = false
                    panel.allowsMultipleSelection = false
                    guard await panel.begin() == .OK, let url = panel.url else {
                        replyHandler(["success": true, "cancelled": true], nil)
                        return
                    }
                    guard handshake == self.handshakeGeneration, self.identity == identity,
                          session.user?.localResearchIdentity == identity,
                          ManagerConfig.shared.baseURL == self.endpoint else {
                        throw ClientDataSourceError.invalidRequest
                    }
                    result = try store.installConnector(from: url)
                case "save": result = try store.save(body)
                case "attach", "detach":
                    guard let accounts = body["account_ids"] as? [String] else { throw ClientDataSourceError.invalidRequest }
                    result = try store.setAttached(accountIDs: accounts, attached: action == "attach")
                case "remove":
                    guard let id = body["id"] as? String else { throw ClientDataSourceError.invalidRequest }
                    result = try store.remove(id: id)
                case "probe", "quote", "account_snapshot", "account_reconcile", "paper_order", "paper_cancel":
                    result = try await store.requestAccount(body, operation: action)
                case "paper_submit":
                    let order = try ClientPaperOrderRequest(operation: action, body: body)
                    let confirmation = NSAlert()
                    confirmation.messageText = L10n.text("提交纸面限价单？")
                    let values = order.parameters
                    confirmation.informativeText = [
                        values["instrument"], values["side"], values["quantity"], values["limit_price"],
                    ].compactMap { $0 }.map { String(describing: $0) }.joined(separator: " · ")
                    confirmation.addButton(withTitle: L10n.text("取消"))
                    confirmation.addButton(withTitle: L10n.text("提交"))
                    guard confirmation.runModal() == .alertSecondButtonReturn,
                          handshake == self.handshakeGeneration, self.identity == identity,
                          session.user?.localResearchIdentity == identity,
                          ManagerConfig.shared.baseURL == self.endpoint else {
                        replyHandler(["success": true, "cancelled": true], nil)
                        return
                    }
                    result = try await store.requestAccount(body, operation: action)
                default: throw ClientDataSourceError.invalidRequest
                }
                guard handshake == self.handshakeGeneration, self.identity == identity,
                      session.user?.localResearchIdentity == identity,
                      ManagerConfig.shared.baseURL == self.endpoint else {
                    replyHandler(["success": false, "code": "source_session_changed"], nil); return
                }
                replyHandler(result, nil)
            } catch {
                let code: String
                switch error {
                case ClientDataSourceError.accountAttached: code = "source_account_attached"
                case ClientDataSourceError.runtimeUnavailable: code = "source_runtime_unavailable"
                case ClientDataSourceError.invalidConfiguration: code = "source_invalid_configuration"
                case ClientDataSourceError.missingCredential: code = "source_credential_missing"
                default: code = "source_request_failed"
                }
                replyHandler(["success": false, "code": code], nil)
            }
        }
    }
}
#endif
