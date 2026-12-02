import SwiftUI
import AppKit

struct LibraryModel: Identifiable, Equatable {
    let choice: ModelChoice?
    let offer: ModelOffer?
    let note: String?
    var id: String { offer?.file ?? choice?.file ?? name }
    var name: String { offer?.name ?? choice?.title ?? "" }
    var role: String { levelName(choice?.role ?? offer?.tier ?? "") }
    var fits: Bool? { choice?.fits ?? offer?.fits }
    var compatible: Bool { fits != false }
    var quant: String { choice?.quant ?? "—" }
    var ram: String { choice.map { MachineInfo.gb($0.gb) } ?? "—" }
    var disk: String { (choice?.diskBytes ?? offer?.size).map(L10n.size) ?? "—" }
    var context: String { choice.map { "\($0.window / 1024)K" } ?? "—" }
    var isDefault: Bool { choice?.isDefault == true }
    var reason: String { L("Serve un Mac più grande") + " · " + ram }
}

final class ModelLibraryStore: ObservableObject {
    @Published var models: [LibraryModel] = []
    @Published var levels: [LocalModelRow] = []
    @Published var info: MachineInfo?
    var machine: String { info?.facts.map { $0.1 }.joined(separator: " · ") ?? L("Questo Mac") }
    var engine: String { info?.runtime ?? L("Motore locale") }
    var warning: String? { info?.warning }
    var installed: Set<String> { Set(models.compactMap { model in
        guard let offer = model.offer, offer.installed || offer.arcLevel != nil else { return nil }
        return model.id
    }) }
    var loaded: Set<String> { Set(models.compactMap { model in
        guard levels.contains(where: { $0.state == "loaded" && ($0.path?.hasSuffix("/" + model.id) == true || $0.model == model.name) }) else { return nil }
        return model.id
    }) }
    var selected: [String:String] {
        var result: [String:String] = [:]
        for model in models {
            if let role = model.offer?.usedBy { result[levelName(role)] = model.id }
        }
        for level in levels {
            if let model = models.first(where: { level.path?.hasSuffix("/" + $0.id) == true || level.model == $0.name }) {
                result[levelName(level.role)] = model.id
            }
        }
        return result
    }
    func pairingSummary(for model: LibraryModel) -> String {
        guard let choice = model.choice, choice.fits, choice.role != "light" else { return model.offer?.about ?? "" }
        return choice.lightBeside ? L("Arc Light accanto") : L("da solo, senza Arc Light")
    }
    var select: (LibraryModel) -> Void = { _ in }
    var download: (LibraryModel) -> Void = { _ in }
    var cancel: (LibraryModel) -> Void = { _ in }
    var remove: (LibraryModel) -> Void = { _ in }
    var showManagement: () -> Void = {}
    var transfers: [LibraryModel] { models.filter { $0.offer?.downloading == true } }
}

private struct LibraryAction: View {
    let model: LibraryModel
    @ObservedObject var store: ModelLibraryStore

    var body: some View {
        if let offer = model.offer {
            if let transfer = offer.download, offer.downloading {
                VStack(alignment: .leading, spacing: 3) {
                    HStack {
                        if transfer.total > 0 {
                            ProgressView(value: Double(transfer.done), total: Double(max(transfer.done, transfer.total)))
                        } else { ProgressView().controlSize(.small) }
                        Button { store.cancel(model) } label: { Image(systemName: "xmark.circle") }
                            .buttonStyle(.plain).accessibilityLabel(L("Annulla download"))
                    }
                    Text(transfer.state == "verifying" ? offer.stateText :
                         L10n.size(transfer.done) + " / " + L10n.size(transfer.total)).font(.caption.monospacedDigit())
                }
            } else if store.installed.contains(model.id) {
                if offer.arcLevel == nil && offer.path != nil {
                    Button { store.remove(model) } label: { Image(systemName: "trash") }
                        .buttonStyle(.plain).accessibilityLabel(L("Rimuovi dal Mac")).help(L("Rimuovi dal Mac"))
                }
            } else if model.compatible {
                Button { store.download(model) } label: { Image(systemName: "arrow.down.circle") }
                    .buttonStyle(.plain).accessibilityLabel(L("Scarica")).help(L("Scarica"))
            }
        }
    }
}

extension Color {
    static let modelSelection = Color(nsColor: EarendelPalette.dynamic(light: 0x116A73, dark: 0x78BBC0))
    static let modelWarning = Color(nsColor: EarendelPalette.dynamic(light: 0x855100, dark: 0xF5AD51))
}

struct SettingsPillStyle: ButtonStyle {
    var primary = false
    @Environment(\.isEnabled) private var enabled
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.font(.system(size: 12, weight: .semibold))
            .foregroundStyle(primary ? Color.white : Color.primary)
            .padding(.horizontal, 13).frame(height: 32)
            .background(primary ? Color(red: 0.055, green: 0.38, blue: 0.41) : Color.primary.opacity(configuration.isPressed ? 0.11 : 0.045), in: Capsule())
            .overlay(Capsule().strokeBorder(Color.primary.opacity(0.14)))
            .contentShape(Rectangle())
            .opacity(enabled ? (configuration.isPressed ? 0.82 : 1) : 0.48)
    }
}

struct SettingsDisclosureMark: View {
    let expanded: Bool
    var body: some View {
        Image(systemName: expanded ? "chevron.down" : "chevron.right")
            .font(.system(size: 10, weight: .semibold)).foregroundStyle(.secondary)
            .frame(width: 12).accessibilityHidden(true)
    }
}


struct LibraryRoles: View {
    @ObservedObject var store: ModelLibraryStore
    @Binding var activeRole: String?
    static let roles = ["Light", "Medium", "Heavy"]

    private func symbol(_ role: String) -> String {
        switch role {
        case "Light": return "bolt.fill"
        case "Medium": return "square.stack.3d.up.fill"
        default: return "cpu.fill"
        }
    }

    private func purpose(_ role: String) -> String {
        switch role {
        case "Light": return L("Smistamento rapido")
        case "Medium": return L("Lavori e chat lunghe")
        default: return L("Lavori impegnativi")
        }
    }

    private func assigned(_ role: String) -> LibraryModel? {
        store.models.first { $0.id == store.selected[role] }
    }

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            ForEach(Self.roles, id: \.self) { role in roleCard(role) }
        }
        .fixedSize(horizontal: false, vertical: true)
    }

    private func roleCard(_ role: String) -> some View {
        let modelName = store.levels.first { levelName($0.role) == role }?.model ?? assigned(role)?.name ?? L("Non assegnato")
        let selected = activeRole == role
        return Button {
            activeRole = selected ? nil : role
        } label: {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 7) {
                    Image(systemName: symbol(role)).foregroundStyle(selected ? Color.modelSelection : .secondary)
                    Text(role).font(.system(size: 13, weight: .semibold))
                    Spacer(minLength: 0)
                    Text("\(store.models.filter { $0.role == role }.count)").font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                }
                Text(modelName)
                    .font(.system(size: 17, weight: .semibold))
                    .fixedSize(horizontal: false, vertical: true)
                Text(purpose(role)).font(.callout).foregroundStyle(.secondary)
            }
            .padding(12)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .background(RoundedRectangle(cornerRadius: 6).fill(selected ? Color.modelSelection.opacity(0.06) : Color.primary.opacity(0.025)))
            .overlay(RoundedRectangle(cornerRadius: 6).stroke(selected ? Color.modelSelection : Color.primary.opacity(0.12), lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Arc " + role + ", " + modelName + ", " + purpose(role))
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

}


struct LocalModelLibrary: View {
    @ObservedObject var store: ModelLibraryStore
    @State private var filter = LibraryFilter.all
    @State private var hoveredFilter: LibraryFilter?
    @FocusState private var focusedFilter: LibraryFilter?
    @State private var query = ""
    @State private var activeRole: String?

    private var roleModels: [LibraryModel] {
        store.models.filter { activeRole == nil || $0.role == activeRole }
    }

    private var matching: [LibraryModel] {
        roleModels.filter { model in
            (query.isEmpty || [model.name, model.role, model.quant].contains { $0.localizedCaseInsensitiveContains(query) }) &&
            (filter == .all || (filter == .disk && store.installed.contains(model.id)) ||
             (filter == .downloads && model.offer?.downloading == true) ||
             (filter == .excluded && !model.compatible))
        }
    }

    var body: some View {
        GeometryReader { geometry in
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    HStack {
                        Text(L("Modelli locali")).font(.system(size: 28, weight: .semibold))
                        Spacer()
                        Button(L("Gestione avanzata")) { store.showManagement() }.buttonStyle(SettingsPillStyle())
                    }
                    LibraryRoles(store: store, activeRole: $activeRole)
                    if !store.transfers.isEmpty && filter != .downloads {
                        Button {
                            activeRole = nil
                            query = ""
                            filter = .downloads
                        } label: {
                            HStack {
                                Image(systemName: "arrow.down.circle")
                                VStack(alignment: .leading) {
                                    ForEach(store.transfers) { model in
                                        if let transfer = model.offer?.download {
                                            Text(model.name + " · " + (model.offer?.stateText ?? ""))
                                            Text(L10n.size(transfer.done) + " / " + L10n.size(transfer.total))
                                                .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                                        }
                                    }
                                }
                                Spacer()
                                Image(systemName: "chevron.right")
                            }
                            .padding(10)
                            .background(Color.modelSelection.opacity(0.08), in: RoundedRectangle(cornerRadius: 8))
                        }.buttonStyle(.plain)
                    }
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: 18) { machine; engine }
                        VStack(alignment: .leading, spacing: 5) { machine; engine }
                    }
                    .font(.caption).foregroundStyle(.secondary)
                    if let warning = store.warning { Label(warning, systemImage: "exclamationmark.triangle").foregroundStyle(Color.modelWarning) }
                    Divider()
                    HStack {
                        heading
                        Spacer()
                        if activeRole != nil {
                            Button(L("Mostra tutti i livelli")) { activeRole = nil }.buttonStyle(SettingsPillStyle())
                        }
                    }
                    tools
                    if matching.isEmpty {
                        Label(filter == .downloads && query.isEmpty ? L("Nessun download in corso") : L("Nessun modello corrispondente"),
                              systemImage: filter == .downloads ? "arrow.down.circle" : "magnifyingglass")
                            .foregroundStyle(.secondary).padding(.vertical, 22)
                    } else {
                        let columnWidth: CGFloat? = geometry.size.width >= 730 ? geometry.size.width * 0.108 : nil
                        ForEach(LibraryRoles.roles, id: \.self) { role in
                            let members = matching.filter { $0.role == role }
                            if !members.isEmpty { group(role, members, columnWidth) }
                        }
                    }
                }
                .padding(.horizontal, geometry.size.width < 600 ? 14 : 22)
                .padding(.top, 6).padding(.bottom, 20)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    private var machine: some View { Label(store.machine, systemImage: "desktopcomputer") }
    private var engine: some View { Label(store.engine, systemImage: "cpu") }

    private var heading: some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text(activeRole.map { L("Libreria") + " · " + $0 } ?? L("Libreria dei modelli")).font(.system(size: 22, weight: .bold))
                Text("\(roleModels.count) " + L("modelli") + "  ·  \(roleModels.filter { store.installed.contains($0.id) }.count) " + L("su disco") + "  ·  \(roleModels.filter { store.loaded.contains($0.id) }.count) " + L("in memoria")).font(.callout).foregroundStyle(.secondary)
                    .font(.callout).foregroundStyle(.secondary)
            }
        }
    }

    private var tools: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 16) { filters; Spacer(minLength: 4); search.frame(width: 175) }
            VStack(alignment: .leading, spacing: 8) { filters; search }
            VStack(alignment: .leading, spacing: 8) {
                Picker(L("Filtra la libreria"), selection: $filter) {
                    ForEach(LibraryFilter.allCases, id: \.self) { Text($0.title).tag($0) }
                }
                search
            }
        }
    }
    private var filters: some View {
        HStack(spacing: 3) {
            ForEach(LibraryFilter.allCases, id: \.self) { item in
                let selected = item == filter
                Button {
                    filter = item
                } label: {
                    HStack(spacing: 6) {
                        Image(systemName: item.symbol)
                            .foregroundStyle(selected ? Color.modelSelection : .secondary)
                        Text(item.title)
                            .foregroundStyle(selected || hoveredFilter == item ? .primary : .secondary)
                    }
                    .font(.system(size: 12, weight: .semibold))
                    .padding(.horizontal, 10)
                    .frame(height: 32)
                    .background(RoundedRectangle(cornerRadius: 6).fill(
                        Color.primary.opacity(hoveredFilter == item ? 0.055 : 0)))
                    .overlay(alignment: .bottom) {
                        if selected { Capsule().fill(Color.modelSelection).frame(height: 1.5).padding(.horizontal, 8) }
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .focused($focusedFilter, equals: item)
                .onHover { inside in
                    if inside { hoveredFilter = item } else if hoveredFilter == item { hoveredFilter = nil }
                }
                .accessibilityLabel(item.title)
                .accessibilityAddTraits(selected ? .isSelected : [])
                .onMoveCommand { direction in
                    let choices = LibraryFilter.allCases
                    guard direction == .left || direction == .right,
                          let index = choices.firstIndex(of: item) else { return }
                    filter = choices[(index + (direction == .left ? -1 : 1) + choices.count) % choices.count]
                    focusedFilter = filter
                }
            }
        }
        .fixedSize()
        .accessibilityElement(children: .contain)
        .accessibilityLabel(L("Filtra la libreria"))
    }
    private var search: some View {
        HStack(spacing: 5) {
            Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
            TextField(L("Cerca un modello"), text: $query).textFieldStyle(.plain)
        }
        .padding(.vertical, 5).padding(.horizontal, 8)
        .background(Color.primary.opacity(0.05), in: RoundedRectangle(cornerRadius: 6))
    }

    private func group(_ title: String, _ models: [LibraryModel], _ columnWidth: CGFloat?) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            if activeRole == nil {
                HStack(spacing: 6) {
                    Image(systemName: title == "Light" ? "bolt.fill" : title == "Medium" ? "square.stack.3d.up.fill" : "cpu.fill")
                        .foregroundStyle(.secondary)
                    Text(title).fontWeight(.semibold)
                    Text("\(models.count)").foregroundStyle(.secondary)
                    Spacer()
                }.font(.callout).padding(.bottom, 8)
            }
            VStack(alignment: .leading, spacing: 0) {
                if let columnWidth {
                    HStack(spacing: 10) {
                        Text(L("Modello")).frame(maxWidth: .infinity, alignment: .leading)
                        ForEach(LibraryMetric.allCases, id: \.self) { Text($0.title).frame(width: columnWidth, alignment: .leading) }
                        Text(L("Copia locale")).frame(width: 154, alignment: .leading)
                    }.font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                        .padding(.horizontal, 12).padding(.vertical, 8)
                        .background(Color.primary.opacity(0.035))
                    Divider()
                }
                ForEach(models) { model in
                    VStack(alignment: .leading, spacing: 7) {
                        HStack(spacing: 10) {
                            identity(model).frame(maxWidth: .infinity, alignment: .leading)
                            if let columnWidth {
                                ForEach(LibraryMetric.allCases, id: \.self) { metric in
                                    Text(metric.value(model)).font(.callout).monospacedDigit()
                                        .frame(width: columnWidth, alignment: .leading)
                                }
                            }
                            local(model).frame(width: 154, alignment: .leading)
                        }
                        if columnWidth == nil {
                            HStack(alignment: .top, spacing: 4) {
                                ForEach(LibraryMetric.allCases, id: \.self) { metric in
                                    VStack(alignment: .leading, spacing: 1) {
                                        Text(metric.title).font(.caption2).foregroundStyle(.secondary)
                                        Text(metric.value(model)).font(.callout).monospacedDigit()
                                    }.frame(maxWidth: .infinity, alignment: .leading)
                                }
                            }
                        }
                    }.padding(.horizontal, 12).padding(.vertical, 9)
                    if model.id != models.last?.id { Divider() }
                }
            }.background(Color(nsColor: .controlBackgroundColor).opacity(0.7), in: RoundedRectangle(cornerRadius: 9))
                .clipShape(RoundedRectangle(cornerRadius: 9))
                .overlay(RoundedRectangle(cornerRadius: 9).strokeBorder(Color.primary.opacity(0.095)))
        }
    }

    private func identity(_ model: LibraryModel) -> some View {
        let selected = store.selected[model.role] == model.id
        return VStack(alignment: .leading, spacing: 4) {
            Text(model.name).font(.system(size: 14, weight: .semibold)).fixedSize(horizontal: false, vertical: true)
            Text(store.pairingSummary(for: model)).font(.caption).foregroundStyle(.secondary)
            if let note = model.note { Text(note).font(.caption).foregroundStyle(Color.modelWarning) }
            if let offer = model.offer, offer.download?.state == "failed" {
                Text(offer.stateText).font(.caption).foregroundStyle(Color.modelWarning)
            }
            HStack(spacing: 6) {
                if selected {
                    Label(L("Assegnato a") + " " + model.role, systemImage: "checkmark.circle.fill")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(Color.modelSelection)
                } else if model.compatible && model.offer != nil {
                    Button(L("Usa come") + " " + model.role) { store.select(model) }
                        .buttonStyle(SettingsPillStyle())
                        .help(store.installed.contains(model.id) ? L("Scegli questo modello") : L("Scarica e scegli questo modello"))
                } else if !model.compatible {
                    CompatibilityNotice(model: model)
                }
                if model.isDefault { Text(L("Predefinito")).foregroundStyle(.secondary) }
            }.font(.caption)
        }
        .frame(minHeight: 54, alignment: .topLeading)
    }

    private func local(_ model: LibraryModel) -> some View {
        HStack(spacing: 8) {
            if model.offer?.downloading != true {
                if store.loaded.contains(model.id) {
                    HStack(spacing: 5) {
                        Circle().fill(Color(red: 0.46, green: 0.73, blue: 0.57)).frame(width: 6, height: 6)
                        Text(L("In memoria"))
                    }
                } else if store.installed.contains(model.id) {
                    Label(L("Su disco"), systemImage: "internaldrive").foregroundStyle(.secondary)
                } else {
                    Text(L("Da scaricare")).foregroundStyle(.secondary)
                }
                Spacer(minLength: 0)
            }
            if model.compatible || store.installed.contains(model.id) {
                LibraryAction(model: model, store: store)
            }
        }.font(.caption)
    }
}

private struct CompatibilityNotice: View {
    let model: LibraryModel
    @State private var showReason = false

    var body: some View {
        Button {
            showReason.toggle()
        } label: {
            HStack(spacing: 4) {
                Image(systemName: "exclamationmark.triangle")
                Text(L("Incompatibile"))
                Image(systemName: "info.circle")
            }
            .foregroundStyle(Color.modelWarning)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(L("Compatibilità") + ": " + model.name)
        .popover(isPresented: $showReason, arrowEdge: .trailing) {
            VStack(alignment: .leading, spacing: 6) {
                Text(L("Memoria per i modelli")).font(.headline)
                Text(model.reason).font(.body).fixedSize(horizontal: false, vertical: true)
            }
            .padding(14)
            .frame(width: 260, alignment: .leading)
        }
    }
}

private enum LibraryFilter: String, CaseIterable {
    case all = "All models", disk = "On disk", downloads = "Downloading", excluded = "Incompatible"
    var title: String { switch self { case .all: return L("Tutti i modelli"); case .disk: return L("Su disco"); case .downloads: return L("In download"); case .excluded: return L("Incompatibili") } }
    var symbol: String {
        switch self {
        case .all: return "square.grid.2x2"
        case .disk: return "internaldrive"
        case .downloads: return "arrow.down.circle"
        case .excluded: return "exclamationmark.triangle"
        }
    }
}

private enum LibraryMetric: String, CaseIterable {
    case ram = "RAM", disk = "Disk", context = "Context", quant = "Quant."
    var title: String { switch self { case .ram: return "RAM"; case .disk: return L("Disco"); case .context: return L("Contesto"); case .quant: return "Quant." } }
    func value(_ m: LibraryModel) -> String {
        switch self { case .ram: return m.ram; case .disk: return m.disk; case .context: return m.context; case .quant: return m.quant }
    }
}
