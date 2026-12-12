// Draws Liftoff's icon (icon.png, 512 px): a dusk gradient tile with a white "airplane.departure" symbol.
//   swift alfred/icon.swift alfred/icon.png
import AppKit

let out = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "icon.png"
let size: CGFloat = 512
guard let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(size), pixelsHigh: Int(size), bitsPerSample: 8,
                                 samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                                 bytesPerRow: 0, bitsPerPixel: 0) else { exit(1) }
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
let tile = NSBezierPath(roundedRect: NSRect(x: 24, y: 24, width: size - 48, height: size - 48), xRadius: 104, yRadius: 104)
NSGradient(colors: [NSColor(srgbRed: 0.98, green: 0.55, blue: 0.30, alpha: 1),
                    NSColor(srgbRed: 0.85, green: 0.27, blue: 0.47, alpha: 1),
                    NSColor(srgbRed: 0.29, green: 0.23, blue: 0.62, alpha: 1)])!.draw(in: tile, angle: -60)
let config = NSImage.SymbolConfiguration(pointSize: 250, weight: .semibold)
if let symbol = NSImage(systemSymbolName: "airplane.departure", accessibilityDescription: nil)?.withSymbolConfiguration(config) {
    let tinted = NSImage(size: symbol.size, flipped: false) { rect in
        symbol.draw(in: rect)
        NSColor.white.set()
        rect.fill(using: .sourceAtop)
        return true
    }
    let s = tinted.size
    tinted.draw(in: NSRect(x: (size - s.width) / 2, y: (size - s.height) / 2, width: s.width, height: s.height))
}
NSGraphicsContext.restoreGraphicsState()
try? rep.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: out))
