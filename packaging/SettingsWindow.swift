import Cocoa
import UniformTypeIdentifiers

/// Impostazioni (⌘,): the two avatars. The window has no grey title bar (WindowChrome): the content
/// runs under a transparent one, on the same page colour as Capacità. A change is saved at once and announced
/// with `AvatarPrefs.changed`; the work window then redraws the sidebar and the chat.
final class SettingsWindowController: NSWindowController, NSTextFieldDelegate {
    let prefs: AvatarPrefs
    let personPreview = AvatarView(.person, side: 56)
    let arcPreview = AvatarView(.arc, side: 56)
    let personKind = NSSegmentedControl(labels: PersonAvatar.allCases.map(\.title), trackingMode: .selectOne, target: nil, action: nil)
    let arcKind = NSSegmentedControl(labels: ArcAvatar.allCases.map(\.title), trackingMode: .selectOne, target: nil, action: nil)
    let nameField = NSTextField(string: "")
    let initialsField = NSTextField(string: "")
    let chooseImage = NSButton(title: "Scegli un’immagine…", target: nil, action: nil)
    let removeImage = NSButton(title: "Rimuovi l’immagine", target: nil, action: nil)
    let message = NSTextField(labelWithString: "")
    /// "App collegate…": opens the MCP/ACP clients' window (ConnectedAppsWindow, ai/mcp-acp-server).
    /// The work window sets `onConnectedApps`; without it the row stays hidden.
    let connectedApps = NSButton(title: "App collegate…", target: nil, action: nil)
    var onConnectedApps: (() -> Void)? { didSet { connectedAppsRow.isHidden = onConnectedApps == nil } }
    private let connectedAppsRow = NSStackView()
    /// Replaced by the check: the panel that picks a file.
    var pickImage: (@escaping (URL?) -> Void) -> Void = { done in
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.png, .jpeg, .heic, .tiff]
        panel.allowsMultipleSelection = false
        panel.prompt = "Usa questa immagine"
        panel.begin { done($0 == .OK ? panel.url : nil) }
    }

    init(prefs: AvatarPrefs = AvatarPrefs()) {
        self.prefs = prefs
        let window = WindowChrome.window(NSRect(x: 0, y: 0, width: 520, height: 420), style: [.titled, .closable, .fullSizeContentView])
        window.title = "Impostazioni"
        window.isReleasedWhenClosed = false
        window.backgroundColor = CapabilitiesPalette.page
        super.init(window: window)
        build()
        load()
    }

    required init?(coder: NSCoder) { nil }

    func show() {
        load()
        window?.center()
        showWindow(nil)
        window?.makeKeyAndOrderFront(nil)
    }

    private func label(_ text: String, size: CGFloat = 13, weight: NSFont.Weight = .regular, quiet: Bool = false) -> NSTextField {
        let field = NSTextField(labelWithString: text)
        field.font = .systemFont(ofSize: size, weight: weight)
        field.textColor = quiet ? CapabilitiesPalette.quiet : CapabilitiesPalette.text
        return field
    }

    private func build() {
        guard let content = window?.contentView else { return }
        personPreview.prefs = prefs
        arcPreview.prefs = prefs
        let heading = label("Impostazioni", size: 22, weight: .semibold)
        let personTitle = label("Il tuo avatar", size: 15, weight: .semibold)
        let personHint = label("Compare accanto ai tuoi messaggi e in fondo alla barra laterale.", quiet: true)
        let arcTitle = label("Avatar di Arc", size: 15, weight: .semibold)
        let arcHint = label("Compare accanto alle risposte di Arc e alla voce Agenti.", quiet: true)
        nameField.placeholderString = "Il tuo nome"
        initialsField.placeholderString = "Iniziali"
        [nameField, initialsField].forEach { $0.delegate = self; $0.translatesAutoresizingMaskIntoConstraints = false }
        initialsField.widthAnchor.constraint(equalToConstant: 72).isActive = true
        nameField.widthAnchor.constraint(equalToConstant: 220).isActive = true
        personKind.target = self
        personKind.action = #selector(personKindChanged(_:))
        arcKind.target = self
        arcKind.action = #selector(arcKindChanged(_:))
        chooseImage.target = self
        chooseImage.action = #selector(choose(_:))
        removeImage.target = self
        removeImage.action = #selector(remove(_:))
        [chooseImage, removeImage].forEach { $0.bezelStyle = .rounded }
        message.textColor = CapabilitiesPalette.quiet
        message.font = .systemFont(ofSize: 12)

        let names = NSStackView(views: [nameField, initialsField])
        names.spacing = 8
        let images = NSStackView(views: [chooseImage, removeImage])
        images.spacing = 8
        let personControls = NSStackView(views: [personKind, names, images, message])
        personControls.orientation = .vertical
        personControls.alignment = .leading
        personControls.spacing = 10
        let personRow = NSStackView(views: [personPreview, personControls])
        personRow.alignment = .top
        personRow.spacing = 16
        let arcRow = NSStackView(views: [arcPreview, arcKind])
        arcRow.alignment = .centerY
        arcRow.spacing = 16
        let appsTitle = label("App collegate", size: 15, weight: .semibold)
        let appsHint = label("I programmi di questo Mac a cui hai permesso di usare Arc.", quiet: true)
        connectedApps.bezelStyle = .rounded
        connectedApps.target = self
        connectedApps.action = #selector(openConnectedApps(_:))
        connectedAppsRow.orientation = .vertical
        connectedAppsRow.alignment = .leading
        connectedAppsRow.spacing = 8
        for view in [appsTitle, appsHint, connectedApps] as [NSView] { connectedAppsRow.addArrangedSubview(view) }
        connectedAppsRow.isHidden = onConnectedApps == nil
        let column = NSStackView(views: [heading, personTitle, personHint, personRow, arcTitle, arcHint, arcRow, connectedAppsRow])
        column.orientation = .vertical
        column.alignment = .leading
        column.spacing = 8
        column.setCustomSpacing(20, after: heading)
        column.setCustomSpacing(12, after: personHint)
        column.setCustomSpacing(28, after: personRow)
        column.setCustomSpacing(12, after: arcHint)
        column.setCustomSpacing(28, after: arcRow)
        column.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(column)
        WindowChrome.addDragArea(to: content)
        NSLayoutConstraint.activate([
            // Under the transparent title bar: clear of the traffic lights.
            column.topAnchor.constraint(equalTo: content.topAnchor, constant: 44),
            column.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 32),
            column.trailingAnchor.constraint(lessThanOrEqualTo: content.trailingAnchor, constant: -32),
            column.bottomAnchor.constraint(lessThanOrEqualTo: content.bottomAnchor, constant: -24),
        ])
    }

    /// Shows the saved choice.
    func load() {
        personKind.selectedSegment = PersonAvatar.allCases.firstIndex(of: prefs.person) ?? 0
        arcKind.selectedSegment = ArcAvatar.allCases.firstIndex(of: prefs.arc) ?? 0
        nameField.stringValue = prefs.name
        initialsField.stringValue = prefs.defaults.string(forKey: AvatarPrefs.initialsKey) ?? ""
        initialsField.placeholderString = avatarInitials(from: prefs.name).isEmpty ? "Iniziali" : avatarInitials(from: prefs.name)
        let image = prefs.personImage != nil
        removeImage.isEnabled = image
        initialsField.isEnabled = prefs.person == .initials
        personPreview.needsDisplay = true
        arcPreview.needsDisplay = true
    }

    /// A choice changed: the previews, the sidebar and the chat redraw.
    private func announce() {
        load()
        NotificationCenter.default.post(name: AvatarPrefs.changed, object: nil)
    }

    @objc func personKindChanged(_ sender: Any?) {
        let picked = PersonAvatar.allCases[max(0, personKind.selectedSegment)]
        if picked == .image, prefs.personImage == nil {
            choose(nil)
            return
        }
        prefs.person = picked
        announce()
    }

    @objc func arcKindChanged(_ sender: Any?) {
        prefs.arc = ArcAvatar.allCases[max(0, arcKind.selectedSegment)]
        announce()
    }

    @objc func choose(_ sender: Any?) {
        pickImage { [weak self] url in
            guard let self else { return }
            if let url {
                self.message.stringValue = self.prefs.savePersonImage(from: url) ? "" : "Questa immagine non si apre. Scegline un’altra."
            }
            self.announce()
        }
    }

    @objc func openConnectedApps(_ sender: Any?) {
        onConnectedApps?()
    }

    @objc func remove(_ sender: Any?) {
        prefs.removePersonImage()
        message.stringValue = ""
        announce()
    }

    func controlTextDidChange(_ notification: Notification) {
        if (notification.object as? NSTextField) === nameField {
            prefs.name = nameField.stringValue
        } else {
            prefs.initials = initialsField.stringValue
        }
        initialsField.placeholderString = avatarInitials(from: prefs.name).isEmpty ? "Iniziali" : avatarInitials(from: prefs.name)
        personPreview.needsDisplay = true
        NotificationCenter.default.post(name: AvatarPrefs.changed, object: nil)
    }
}
