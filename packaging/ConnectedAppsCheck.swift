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
        // Impostazioni › App collegate: approved clients with dates, then the pending requests.
        let all = json(#"{"clients": [{"id": "t1", "name": "test", "kind": "mcp", "created": 1793000000, "approved": 1793000100, "last_used": null}, {"id": "z2", "name": "Zed", "kind": "acp", "created": 1793000000, "approved": 1793000200, "last_used": 1793086600}, {"id": "p3", "name": "Cursor", "kind": "mcp", "created": 1793090000, "approved": null, "code": "ABC123"}]}"#)
        let lists = connectedClients(all)
        expect(lists?.approved.map(\.id) == ["z2", "t1"], "approved, most recently used first: \(String(describing: lists?.approved.map(\.id)))")
        expect(lists?.pending.map(\.id) == ["p3"], "pending apart")
        expect(connectedClients(json(#"{"clients": []}"#))?.approved.isEmpty == true, "an empty list is a list")
        expect(connectedClients(json(#"{"reason": "x"}"#)) == nil && connectedClients(nil) == nil, "no list")
        let rome = TimeZone(identifier: "Europe/Rome")!
        let now = Date(timeIntervalSince1970: 1793090000)
        let zed = clientRow(lists!.approved[0], now: now, zone: rome)
        expect(zed.title == "Zed · editor (ACP)", "kind in words: \(zed.title)")
        expect(zed.detail.contains("Collegata il ") && zed.detail.contains("ultimo uso "), "dates shown: \(zed.detail)")
        let unused = clientRow(lists!.approved[1], now: now, zone: rome)
        expect(unused.title == "test · app (MCP)" && unused.detail.hasSuffix("mai usata"), "never used: \(unused.detail)")
        let waitingRow = clientRow(lists!.pending[0], now: now, zone: rome)
        expect(waitingRow.detail.hasPrefix("In attesa") && waitingRow.detail.contains("ABC123"), "pending shows its code: \(waitingRow.detail)")
        let revoke = revokePrompt(lists!.approved[0])
        expect(revoke.title == "Revocare «Zed»?" && revoke.detail.contains("nuovo permesso"), "revoke explains what follows")
        expect(connectedAppsEmpty.contains("earendel-host mcp"), "the empty list says how to connect one")
        print("ok")
    }
}
