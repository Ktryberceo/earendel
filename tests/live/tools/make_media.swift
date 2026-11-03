import AVFoundation
import CoreGraphics
import CoreText
import Foundation

// make_media: synthetic media for the live inventory's part H (tests/live/inventory_parts/part_h.py),
// made with Apple's frameworks only, so a check knows exactly what a file shows and says.
//
//   make_media scan <out.pdf> <line> [<line>…]
//       one A4 page at 200 dpi holding only a picture of the lines: no text layer, as a scanner gives.
//   make_media video <out.mov> <audio file> <text1> <hex1> <text2> <hex2>
//       640×360 H.264 at 10 fps as long as the audio: the first half a <hex1> background with <text1>,
//       the second half <hex2> with <text2>; the audio as its sound track.
// Exit 0 on success, 1 with a message on stderr otherwise.

func fail(_ message: String) -> Never {
    FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
    exit(1)
}

func color(_ hex: String) -> CGColor {
    let v = UInt32(hex.trimmingCharacters(in: CharacterSet(charactersIn: "#")), radix: 16) ?? 0
    return CGColor(red: CGFloat((v >> 16) & 0xff) / 255, green: CGFloat((v >> 8) & 0xff) / 255,
                   blue: CGFloat(v & 0xff) / 255, alpha: 1)
}

/// A bitmap with `lines` drawn in black (or white on a dark background) from the top.
func picture(width: Int, height: Int, background: CGColor, lines: [String], size: CGFloat) -> CGImage {
    let space = CGColorSpaceCreateDeviceRGB()
    guard let ctx = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                              space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { fail("no bitmap") }
    ctx.setFillColor(background)
    ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))
    let comps = background.components ?? [1, 1, 1]
    let dark = (comps[0] + comps[min(1, comps.count - 1)] + comps[min(2, comps.count - 1)]) / 3 < 0.5
    let ink = dark ? CGColor(red: 1, green: 1, blue: 1, alpha: 1) : CGColor(red: 0, green: 0, blue: 0, alpha: 1)
    let font = CTFontCreateWithName("Helvetica-Bold" as CFString, size, nil)
    var y = CGFloat(height) - size * 1.8
    for line in lines {
        let attrs: [NSAttributedString.Key: Any] = [NSAttributedString.Key(kCTFontAttributeName as String): font,
                                                    NSAttributedString.Key(kCTForegroundColorAttributeName as String): ink]
        let ctLine = CTLineCreateWithAttributedString(NSAttributedString(string: line, attributes: attrs))
        ctx.textPosition = CGPoint(x: size, y: y)
        CTLineDraw(ctLine, ctx)
        y -= size * 1.6
    }
    guard let image = ctx.makeImage() else { fail("no image") }
    return image
}

func scan(_ out: URL, _ lines: [String]) {
    // A4 at 200 dpi; the PDF page is A4 in points and holds only the image.
    let image = picture(width: 1654, height: 2339, background: CGColor(red: 0.97, green: 0.96, blue: 0.93, alpha: 1),
                        lines: lines, size: 64)
    var box = CGRect(x: 0, y: 0, width: 595, height: 842)
    guard let pdf = CGContext(out as CFURL, mediaBox: &box, nil) else { fail("cannot write \(out.path)") }
    pdf.beginPDFPage(nil)
    pdf.draw(image, in: box)
    pdf.endPDFPage()
    pdf.closePDF()
}

func pixelBuffer(_ image: CGImage) -> CVPixelBuffer {
    var buffer: CVPixelBuffer?
    let attrs = [kCVPixelBufferCGImageCompatibilityKey: true, kCVPixelBufferCGBitmapContextCompatibilityKey: true] as CFDictionary
    CVPixelBufferCreate(kCFAllocatorDefault, image.width, image.height, kCVPixelFormatType_32ARGB, attrs, &buffer)
    guard let pb = buffer else { fail("no pixel buffer") }
    CVPixelBufferLockBaseAddress(pb, [])
    let ctx = CGContext(data: CVPixelBufferGetBaseAddress(pb), width: image.width, height: image.height, bitsPerComponent: 8,
                        bytesPerRow: CVPixelBufferGetBytesPerRow(pb), space: CGColorSpaceCreateDeviceRGB(),
                        bitmapInfo: CGImageAlphaInfo.noneSkipFirst.rawValue)
    ctx?.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
    CVPixelBufferUnlockBaseAddress(pb, [])
    return pb
}

func wait(_ done: @escaping (@escaping () -> Void) -> Void) {
    let sem = DispatchSemaphore(value: 0)
    done { sem.signal() }
    sem.wait()
}

func video(_ out: URL, audio: URL, _ a: (String, String), _ b: (String, String)) {
    let sound = AVURLAsset(url: audio)
    let seconds = max(4.0, CMTimeGetSeconds(sound.duration))
    let silent = out.deletingLastPathComponent().appendingPathComponent(".silent-\(out.lastPathComponent)")
    try? FileManager.default.removeItem(at: silent)
    try? FileManager.default.removeItem(at: out)
    guard let writer = try? AVAssetWriter(outputURL: silent, fileType: .mov) else { fail("no writer") }
    let input = AVAssetWriterInput(mediaType: .video, outputSettings: [AVVideoCodecKey: AVVideoCodecType.h264,
                                                                       AVVideoWidthKey: 640, AVVideoHeightKey: 360])
    let adaptor = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: input, sourcePixelBufferAttributes: nil)
    writer.add(input)
    writer.startWriting()
    writer.startSession(atSourceTime: .zero)
    let first = pixelBuffer(picture(width: 640, height: 360, background: color(a.1), lines: [a.0], size: 56))
    let second = pixelBuffer(picture(width: 640, height: 360, background: color(b.1), lines: [b.0], size: 56))
    let fps: Int32 = 10
    let frames = Int(seconds * Double(fps))
    for i in 0..<frames {
        while !input.isReadyForMoreMediaData { usleep(2000) }
        adaptor.append(i < frames / 2 ? first : second, withPresentationTime: CMTime(value: CMTimeValue(i), timescale: fps))
    }
    input.markAsFinished()
    wait { done in writer.finishWriting { done() } }
    if writer.status != .completed { fail("video: \(writer.error?.localizedDescription ?? "not completed")") }

    let mix = AVMutableComposition()
    let picture = AVURLAsset(url: silent)
    let range = CMTimeRange(start: .zero, duration: picture.duration)
    guard let vt = picture.tracks(withMediaType: .video).first,
          let vTrack = mix.addMutableTrack(withMediaType: .video, preferredTrackID: kCMPersistentTrackID_Invalid) else { fail("no video track") }
    try? vTrack.insertTimeRange(range, of: vt, at: .zero)
    if let at = sound.tracks(withMediaType: .audio).first,
       let aTrack = mix.addMutableTrack(withMediaType: .audio, preferredTrackID: kCMPersistentTrackID_Invalid) {
        try? aTrack.insertTimeRange(CMTimeRange(start: .zero, duration: min(sound.duration, picture.duration)), of: at, at: .zero)
    }
    guard let export = AVAssetExportSession(asset: mix, presetName: AVAssetExportPresetHighestQuality) else { fail("no export") }
    export.outputURL = out
    export.outputFileType = .mov
    wait { done in export.exportAsynchronously { done() } }
    try? FileManager.default.removeItem(at: silent)
    if export.status != .completed { fail("export: \(export.error?.localizedDescription ?? "not completed")") }
}

let args = CommandLine.arguments
guard args.count >= 3 else { fail("usage: make_media scan <out.pdf> <line>… | video <out.mov> <audio> <t1> <hex1> <t2> <hex2>") }
let out = URL(fileURLWithPath: args[2])
switch args[1] {
case "scan" where args.count >= 4:
    scan(out, Array(args[3...]))
case "video" where args.count == 8:
    video(out, audio: URL(fileURLWithPath: args[3]), (args[4], args[5]), (args[6], args[7]))
default:
    fail("unknown command or wrong arguments: \(args[1...].joined(separator: " "))")
}
