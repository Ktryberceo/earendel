import Foundation

/// Run by tests/test_connected_apps.py: swiftc ConnectedApps.swift ConnectedAppsCheck.swift; exits non-zero on failure.
@main
enum ConnectedAppsCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func main() {
        let json = { (text: String) in Data(text.utf8) }
        let listed = json(#"{"clients": [{"id": "a1", "name": "Cursor", "kind": "mcp", "approved": null, "code": "A1B2C3", "same_name_approved": true}, {"id": "b2", "name": "Zed", "kind": "acp"}, {"id": "c3", "name": "Old", "approved": 1793000000.5}]}"#)
        let waiting = pendingClients(listed, answered: [])
        expect(waiting == [PendingClient(id: "a1", name: "Cursor", kind: "mcp", code: "A1B2C3", sameNameApproved: true), PendingClient(id: "b2", name: "Zed", kind: "acp")], "pending only, in order")
        let warned = clientPrompt(waiting![0]).detail
        expect(warned.contains("A1B2C3") && warned.contains("già collegata"), "code and same-name warning shown")
        expect(pendingClients(listed, answered: ["a1"]) == [PendingClient(id: "b2", name: "Zed", kind: "acp")], "an answered client is not asked again")
        expect(pendingClients(json(#"{"reason": "authentication_required"}"#), answered: []) == nil, "no list")
        expect(pendingClients(nil, answered: []) == nil, "no reply")
        let prompt = clientPrompt(PendingClient(id: "b2", name: "Zed", kind: "acp"))
        expect(prompt.title == "«Zed» vuole usare Arc", "title names the client")
        expect(prompt.detail.contains("permesso"), "an editor's edits need permission")
        expect(clientPrompt(PendingClient(id: "a1", name: "Cursor", kind: "mcp")).detail.contains("revocarla"), "an app can be revoked")
        print("ok")
    }
}
