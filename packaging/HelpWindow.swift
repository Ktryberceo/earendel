import Cocoa

/// Aiuto › Aiuto di Earendel (⌘?): one window with what Earendel does and where each thing is, in
/// a few short sections. No network and no page: the text is the app's own, so it opens offline.
enum EarendelHelp {
    struct Section: Equatable {
        let title: String
        let text: String
    }

    static let title = L("Aiuto di Earendel")

    static let sections: [Section] = [
        Section(title: L("Cosa fa Earendel"),
                text: L("Arc, l'assistente di Earendel, lavora sul tuo Mac con modelli aperti eseguiti in locale dal motore integrato di Earendel. Le sessioni, i progetti e i file restano sul Mac.")),
        Section(title: L("Iniziare"),
                text: L("Nuova sessione (⌘N) apre una conversazione. Scrivi cosa ti serve: Arc risponde, oppure avvia un lavoro sul progetto quando la richiesta lo chiede.")),
        Section(title: L("Lavorare su un progetto"),
                text: L("Importa una cartella tra i progetti di Arc dalla finestra Progetti, con «Importa cartella…». Con «Progetto» attivo sopra il campo di testo, i messaggi di quella sessione vanno al lavoro sul progetto, con build e test.")),
        Section(title: L("Vedere cosa fa Arc"),
                text: L("Attività di Arc racconta i lavori passo per passo, con il comando esatto su richiesta. Agenti mostra i sotto-agenti di Arc al lavoro. Ferma interrompe un lavoro e chiede prima conferma.")),
        Section(title: L("File e terminale"),
                text: L("Il pannello laterale (⌥⌘B) tiene una scheda per sezione: Modifiche, Browser, File, Terminale e Attività in background (⌥⌘1…⌥⌘5, o dal «+»). Mostra il terminale (⌃⌘T) apre o chiude i terminali in basso; si chiudono quando esci da Earendel.")),
        Section(title: L("Sessioni"),
                text: L("Fai clic con il tasto destro su una sessione, nella barra laterale o nelle schede, per rinominarla o eliminarla. Elimina chiede sempre conferma.")),
        Section(title: L("Impostazioni"),
                text: L("Le combinazioni indicate in questo aiuto sono quelle predefinite. Impostazioni (⌘,) raccoglie modelli, aspetto, scorciatoie, sicurezza e voce. Cerca un'impostazione con ⌘F. Le scorciatoie si cambiano in Impostazioni › Scorciatoie.")),
    ]

    /// The window's text: each section's title in bold, then its text.
    static func text(_ sections: [Section] = sections) -> NSAttributedString {
        let result = NSMutableAttributedString()
        let paragraph = NSMutableParagraphStyle()
        paragraph.paragraphSpacing = 6
        paragraph.lineSpacing = 2
        for (index, section) in sections.enumerated() {
            if index > 0 { result.append(NSAttributedString(string: "\n")) }
            result.append(NSAttributedString(string: section.title + "\n", attributes: [
                .font: NSFont.systemFont(ofSize: 15, weight: .semibold), .foregroundColor: NSColor.labelColor, .paragraphStyle: paragraph,
            ]))
            result.append(NSAttributedString(string: section.text + "\n", attributes: [
                .font: NSFont.systemFont(ofSize: 13), .foregroundColor: NSColor.labelColor, .paragraphStyle: paragraph,
            ]))
        }
        return result
    }
}

final class HelpWindow: NSObject {
    let panel = WindowChrome.panel(NSRect(x: 0, y: 0, width: 520, height: 560), style: [.titled, .closable, .resizable])
    let body = NSTextView()

    override init() {
        super.init()
        panel.title = EarendelHelp.title
        panel.isReleasedWhenClosed = false
        panel.hidesOnDeactivate = false
        panel.minSize = NSSize(width: 380, height: 320)
        body.isEditable = false
        body.isSelectable = true
        body.drawsBackground = false
        body.textContainerInset = NSSize(width: 20, height: 18)
        body.textStorage?.setAttributedString(EarendelHelp.text())
        body.setAccessibilityLabel(EarendelHelp.title)
        let scroll = NSScrollView()
        scroll.hasVerticalScroller = true
        scroll.drawsBackground = false
        scroll.documentView = body
        body.autoresizingMask = [.width]
        body.isVerticallyResizable = true
        body.textContainer?.widthTracksTextView = true
        scroll.translatesAutoresizingMaskIntoConstraints = false
        let content = panel.contentView!
        content.addSubview(scroll)
        NSLayoutConstraint.activate([
            scroll.leadingAnchor.constraint(equalTo: content.leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            scroll.topAnchor.constraint(equalTo: content.safeAreaLayoutGuide.topAnchor),
            scroll.bottomAnchor.constraint(equalTo: content.bottomAnchor),
        ])
        WindowChrome.place(panel)
    }

    func show() {
        panel.makeKeyAndOrderFront(nil)
    }
}
