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

// Impostazioni › App collegate (ConnectedAppsWindow.swift): every client of this account.

/// One row of `GET /earendel/clients`. Times are the host's epoch seconds.
struct ConnectedClient: Equatable {
    let id: String
    let name: String
    let kind: String
    let code: String
    let created: Date?
    let approved: Date?
    let lastUsed: Date?
}

/// The approved clients, most recently used first, and the requests still waiting, oldest first.
func connectedClients(_ data: Data?) -> (approved: [ConnectedClient], pending: [ConnectedClient])? {
    guard let data, let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
          let rows = object["clients"] as? [[String: Any]] else { return nil }
    let date = { (value: Any?) -> Date? in (value as? NSNumber).map { Date(timeIntervalSince1970: $0.doubleValue) } }
    let all = rows.compactMap { row -> ConnectedClient? in
        guard let id = row["id"] as? String, let name = row["name"] as? String else { return nil }
        return ConnectedClient(id: id, name: name, kind: (row["kind"] as? String) ?? "mcp", code: (row["code"] as? String) ?? "",
                               created: date(row["created"]), approved: date(row["approved"]), lastUsed: date(row["last_used"]))
    }
    let recent = { (c: ConnectedClient) in c.lastUsed ?? c.approved ?? .distantPast }
    let approved = all.filter { $0.approved != nil }.sorted { recent($0) > recent($1) }
    let pending = all.filter { $0.approved == nil }.sorted { ($0.created ?? .distantPast) < ($1.created ?? .distantPast) }
    return (approved, pending)
}

/// What a row says: the name with the kind in words, then its dates or that it waits.
func clientRow(_ client: ConnectedClient, now: Date = Date(), zone: TimeZone = .current) -> (title: String, detail: String) {
    let kind = client.kind == "acp" ? "editor (ACP)" : "app (MCP)"
    let day = DateFormatter()
    day.locale = Locale(identifier: "it_IT")
    day.timeZone = zone
    day.dateFormat = "d MMM yyyy"
    let relative = RelativeDateTimeFormatter()
    relative.locale = Locale(identifier: "it_IT")
    let title = "\(client.name) · \(kind)"
    guard let approved = client.approved else {
        let asked = client.created.map { " dal \(day.string(from: $0))" } ?? ""
        let code = client.code.isEmpty ? "" : " · codice \(client.code)"
        return (title, "In attesa del tuo permesso\(asked)\(code)")
    }
    let used = client.lastUsed.map { "ultimo uso \(relative.localizedString(for: $0, relativeTo: now))" } ?? "mai usata"
    return (title, "Collegata il \(day.string(from: approved)) · \(used)")
}

/// The confirmation before a revoke.
func revokePrompt(_ client: ConnectedClient) -> (title: String, detail: String) {
    ("Revocare «\(client.name)»?",
     "«\(client.name)» non potrà più usare Arc da questo Mac. Se la usi di nuovo, ti chiederà un nuovo permesso.")
}

/// Shown when no client is connected.
let connectedAppsEmpty = "Nessuna app collegata. Per collegarne una, aggiungi Earendel alla sua configurazione con il comando earendel-host mcp (earendel-host acp per un editor): la prima volta ti chiederà il permesso qui."
