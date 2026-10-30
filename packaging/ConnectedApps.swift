import Foundation

/// External clients (MCP apps, ACP editors) waiting for the person's answer, from
/// `GET /earendel/clients` (host/crates/host/src/external/clients.rs). Pure logic; the prompt is
/// `ClientApprovals` in EarendelWindow.swift.
struct PendingClient: Equatable {
    let id: String
    let name: String
    let kind: String
    var code: String = ""
    var sameNameApproved = false
}

/// The listed clients not approved yet, oldest first, without those already answered.
func pendingClients(_ data: Data?, answered: Set<String>) -> [PendingClient]? {
    guard let data, let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
          let rows = object["clients"] as? [[String: Any]] else { return nil }
    return rows.compactMap { row in
        guard let id = row["id"] as? String, let name = row["name"] as? String, !answered.contains(id) else { return nil }
        guard row["approved"] == nil || row["approved"] is NSNull else { return nil }
        return PendingClient(id: id, name: name, kind: (row["kind"] as? String) ?? "mcp",
                             code: (row["code"] as? String) ?? "", sameNameApproved: (row["same_name_approved"] as? Bool) ?? false)
    }
}

/// The question the person answers, in the app's words.
func clientPrompt(_ client: PendingClient) -> (title: String, detail: String) {
    let title = "«\(client.name)» vuole usare Arc"
    let detail = client.kind == "acp"
        ? "Un editor chiede di usare Arc come agente di programmazione su questo Mac. Ogni modifica ai file arriva all'editor solo dopo il tuo permesso."
        : "Un'app su questo Mac chiede di parlare con Arc, leggere i tuoi artefatti e avviare progetti a tuo nome. Tutto resta su questo Mac; puoi revocarla quando vuoi."
    var lines = [detail]
    if !client.code.isEmpty { lines.append("Codice del collegamento: \(client.code).") }
    if client.sameNameApproved { lines.append("Attenzione: un'app con questo nome è già collegata. Se non hai appena aggiunto «\(client.name)», non consentire.") }
    return (title, lines.joined(separator: "\n\n"))
}
