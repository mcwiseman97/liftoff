// Draws a disk image window background at 1x and 2x: a vertical gradient in two colors with a soft arrow
// from the app's spot to the Applications shortcut and the words "Drag to Applications".
//   swift background.swift <out folder> <width> <height> <top #hex> <bottom #hex> <text #hex> <appX,appY,appsX,appsY>
import AppKit

let args = CommandLine.arguments
guard args.count >= 8 else {
    FileHandle.standardError.write("usage: background.swift out w h top bottom text ax,ay,bx,by\n".data(using: .utf8)!)
    exit(2)
}
let out = args[1]
let width = CGFloat(Double(args[2]) ?? 640), height = CGFloat(Double(args[3]) ?? 420)
let points = args[7].split(separator: ",").compactMap { Double($0) }.map { CGFloat($0) }

func color(_ hex: String) -> NSColor {
    var s = hex.trimmingCharacters(in: .whitespaces)
    if s.hasPrefix("#") { s.removeFirst() }
    let v = UInt32(s, radix: 16) ?? 0x333333
    return NSColor(srgbRed: CGFloat((v >> 16) & 0xff) / 255, green: CGFloat((v >> 8) & 0xff) / 255,
                   blue: CGFloat(v & 0xff) / 255, alpha: 1)
}

let top = color(args[4]), bottom = color(args[5]), ink = color(args[6])

func draw(scale: CGFloat, to path: String) {
    let pw = Int(width * scale), ph = Int(height * scale)
    guard let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pw, pixelsHigh: ph, bitsPerSample: 8,
                                     samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                                     bytesPerRow: 0, bitsPerPixel: 0) else { exit(1) }
    rep.size = NSSize(width: width, height: height)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    NSGradient(starting: top, ending: bottom)!.draw(in: NSRect(x: 0, y: 0, width: width, height: height), angle: -90)

    if points.count == 4 {
        // Finder's icon positions count from the top-left; AppKit's from the bottom-left.
        let y = height - points[1]
        let from = points[0] + 70, to = points[2] - 70
        let arrow = NSBezierPath()
        arrow.move(to: NSPoint(x: from, y: y))
        arrow.line(to: NSPoint(x: to - 14, y: y))
        arrow.lineWidth = 3
        arrow.lineCapStyle = .round
        ink.withAlphaComponent(0.55).setStroke()
        arrow.stroke()
        let head = NSBezierPath()
        head.move(to: NSPoint(x: to - 22, y: y + 10))
        head.line(to: NSPoint(x: to - 6, y: y))
        head.line(to: NSPoint(x: to - 22, y: y - 10))
        head.lineWidth = 3
        head.lineCapStyle = .round
        head.lineJoinStyle = .round
        head.stroke()

        let text = "Drag to Applications" as NSString
        let attrs: [NSAttributedString.Key: Any] = [.font: NSFont.systemFont(ofSize: 15, weight: .medium),
                                                    .foregroundColor: ink.withAlphaComponent(0.8)]
        let size = text.size(withAttributes: attrs)
        text.draw(at: NSPoint(x: (width - size.width) / 2, y: 52), withAttributes: attrs)
    }
    NSGraphicsContext.restoreGraphicsState()
    guard let png = rep.representation(using: .png, properties: [:]) else { exit(1) }
    try? png.write(to: URL(fileURLWithPath: path))
}

draw(scale: 1, to: out + "/background.png")
draw(scale: 2, to: out + "/background@2x.png")
