import AppKit

let size = NSSize(width: 720, height: 180)
let image = NSImage(size: size)
image.lockFocus()
NSColor.white.set()
NSBezierPath.fill(NSRect(origin: .zero, size: size))
("ARC-4821" as NSString).draw(
    at: NSPoint(x: 36, y: 48),
    withAttributes: [
        .font: NSFont.boldSystemFont(ofSize: 72),
        .foregroundColor: NSColor.black,
    ]
)
image.unlockFocus()
guard let tiff = image.tiffRepresentation,
      let rep = NSBitmapImageRep(data: tiff),
      let png = rep.representation(using: .png, properties: [:])
else {
    fputs("png\n", stderr)
    exit(1)
}
try png.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
