// Draws a disk image window background at 1x and 2x, from a JSON description Liftoff writes:
//   swift background.swift <out folder> <spec.json>
// Writes background.png and background@2x.png, and preview.png too when the spec names an app icon (the window
// as people will see it: the background, the two icons, and their names).
//
// Finder writes the icon names in black on any background picture, even in Dark Mode. So on a dark background a
// light card goes behind each icon (and its name), and the light standard design needs none.
import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct Spec: Decodable {
    var width: Double = 640, height: Double = 420
    var top = "#F8F9FC", bottom = "#E7ECF5"     // background gradient
    var text = "#4A5263"                        // tagline and hint
    var accent = "#1F2A44"                      // title and arrow
    var title = "", tagline = "", hint = "Drag to Applications"
    var pattern = "none"                        // none | ruled | dots | grid
    var app: [Double] = [170, 228], apps: [Double] = [470, 228]   // icon centers, Finder's top-left points
    var cards: Bool?                            // nil: only when the background is dark
    var previewIcon: String?                    // the app's icon (PNG), for preview.png
    var appName: String?
}

let args = CommandLine.arguments
guard args.count >= 3, let data = FileManager.default.contents(atPath: args[2]) else {
    FileHandle.standardError.write("usage: background.swift <out folder> <spec.json>\n".data(using: .utf8)!)
    exit(2)
}
let spec: Spec
do { spec = try JSONDecoder().decode(Spec.self, from: data) } catch {
    FileHandle.standardError.write("bad spec: \(error)\n".data(using: .utf8)!); exit(2)
}
let out = args[1]
let size = CGSize(width: spec.width, height: spec.height)

func rgb(_ hex: String) -> (Double, Double, Double) {
    var s = hex.trimmingCharacters(in: .whitespaces)
    if s.hasPrefix("#") { s.removeFirst() }
    let v = UInt32(s, radix: 16) ?? 0x333333
    return (Double(v >> 16 & 0xFF) / 255, Double(v >> 8 & 0xFF) / 255, Double(v & 0xFF) / 255)
}
func color(_ hex: String, _ a: Double = 1) -> Color { let c = rgb(hex); return Color(.sRGB, red: c.0, green: c.1, blue: c.2, opacity: a) }
func luminance(_ hex: String) -> Double { let c = rgb(hex); return 0.2126 * c.0 + 0.7152 * c.1 + 0.0722 * c.2 }

// The icon names sit around y 285–301: is the background there dark?
let labelY = (spec.app[1] + 65) / spec.height
let mid = luminance(spec.top) * (1 - labelY) + luminance(spec.bottom) * labelY
let cards = spec.cards ?? (mid < 0.55)
let text = color(spec.text), accent = color(spec.accent)
let lineColor = mid < 0.45 ? Color.white.opacity(0.10) : color(spec.accent, 0.12)

struct Pattern: View {
    var body: some View {
        Canvas { c, s in
            switch spec.pattern {
            case "ruled":   // a journal page: rules every 28 pt (names and hint fall between them) and a margin line
                var y: CGFloat = 140
                while y < s.height - 8 { c.fill(Path(CGRect(x: 0, y: y, width: s.width, height: 1)), with: .color(lineColor)); y += 28 }
                c.fill(Path(CGRect(x: 54, y: 0, width: 1.5, height: s.height)), with: .color(Color(.sRGB, red: 0.89, green: 0.41, blue: 0.35, opacity: 0.35)))
            case "dots":
                var y: CGFloat = 8
                while y < s.height { var x: CGFloat = 8
                    while x < s.width { c.fill(Path(ellipseIn: CGRect(x: x - 1.2, y: y - 1.2, width: 2.4, height: 2.4)), with: .color(lineColor)); x += 16 }
                    y += 16 }
            case "grid":
                var v: CGFloat = 0
                while v < s.width { c.fill(Path(CGRect(x: v, y: 0, width: 1, height: s.height)), with: .color(lineColor)); v += 28 }
                v = 0
                while v < s.height { c.fill(Path(CGRect(x: 0, y: v, width: s.width, height: 1)), with: .color(lineColor)); v += 28 }
            default: break
            }
        }
    }
}

struct Arrow: View {
    var body: some View {
        Canvas { c, _ in
            let pad: Double = cards ? 80 : 72      // clear of the cards' edges (68 from the icon's center)
            let start = CGPoint(x: spec.app[0] + pad, y: spec.app[1] - 6), end = CGPoint(x: spec.apps[0] - pad - 2, y: spec.apps[1] - 6)
            let control = CGPoint(x: (start.x + end.x) / 2, y: start.y - 34)
            var p = Path()
            p.move(to: start)
            p.addQuadCurve(to: end, control: control)
            c.stroke(p, with: .color(accent.opacity(0.7)), style: StrokeStyle(lineWidth: 3, lineCap: .round, dash: [0.1, 9]))
            let dx = end.x - control.x, dy = end.y - control.y, len = max(1, sqrt(dx * dx + dy * dy))
            let ux = dx / len, uy = dy / len
            var head = Path()
            head.move(to: CGPoint(x: end.x - 13 * ux - 9 * uy, y: end.y - 13 * uy + 9 * ux))
            head.addLine(to: end)
            head.addLine(to: CGPoint(x: end.x - 13 * ux + 9 * uy, y: end.y - 13 * uy - 9 * ux))
            c.stroke(head, with: .color(accent.opacity(0.8)), style: StrokeStyle(lineWidth: 3, lineCap: .round, lineJoin: .round))
        }
    }
}

struct Card: View {
    var body: some View {
        RoundedRectangle(cornerRadius: 24, style: .continuous)
            .fill(Color.white.opacity(0.94))
            .shadow(color: .black.opacity(0.18), radius: 12, y: 5)
            .frame(width: 136, height: 140)
    }
}

struct Background: View {
    var body: some View {
        ZStack(alignment: .topLeading) {
            LinearGradient(colors: [color(spec.top), color(spec.bottom)], startPoint: .top, endPoint: .bottom)
            Pattern()
            if !spec.title.isEmpty || !spec.tagline.isEmpty {
                VStack(spacing: 5) {
                    if !spec.title.isEmpty {
                        Text(spec.title).font(.system(size: 28, weight: .semibold)).foregroundStyle(accent).lineLimit(1)
                            .minimumScaleFactor(0.6)
                    }
                    if !spec.tagline.isEmpty {
                        Text(spec.tagline).font(.system(size: 13)).foregroundStyle(text.opacity(0.9)).lineLimit(1)
                    }
                }
                .frame(width: size.width - 120).position(x: size.width / 2, y: spec.tagline.isEmpty ? 72 : 76)
            }
            if cards {
                Card().position(x: spec.app[0], y: spec.app[1] + 12)
                Card().position(x: spec.apps[0], y: spec.apps[1] + 12)
            }
            Arrow()
            if !spec.hint.isEmpty {
                Text(spec.hint).font(.system(size: 13, weight: .medium)).foregroundStyle(text.opacity(0.95))
                    .frame(width: size.width).position(x: size.width / 2, y: 377)
            }
        }
        .frame(width: size.width, height: size.height)
    }
}

/// The window as people see it: the background with the app and Applications icons and their black names.
struct Preview: View {
    let icon: NSImage
    var body: some View {
        ZStack(alignment: .topLeading) {
            Background()
            ForEach(0..<2, id: \.self) { i in
                let pos = i == 0 ? spec.app : spec.apps
                VStack(spacing: 6) {
                    Image(nsImage: i == 0 ? icon : NSWorkspace.shared.icon(forFile: "/Applications"))
                        .resizable().frame(width: 96, height: 96)
                    Text(i == 0 ? (spec.appName ?? "App") : "Applications").font(.system(size: 13)).foregroundStyle(.black)
                }
                .position(x: pos[0], y: pos[1] + 12)
            }
        }
        .frame(width: size.width, height: size.height)
    }
}

@MainActor func write<V: View>(_ view: V, scale: CGFloat, to name: String) {
    let r = ImageRenderer(content: view)
    r.scale = scale
    guard let cg = r.cgImage, let png = NSBitmapImageRep(cgImage: cg).representation(using: .png, properties: [:]) else {
        FileHandle.standardError.write("couldn't draw \(name)\n".data(using: .utf8)!); exit(1)
    }
    try! png.write(to: URL(fileURLWithPath: out).appendingPathComponent(name))
}

MainActor.assumeIsolated {
    write(Background(), scale: 1, to: "background.png")
    write(Background(), scale: 2, to: "background@2x.png")
    if let path = spec.previewIcon {     // "" draws the preview with a generic app icon
        let icon = NSImage(contentsOfFile: path) ?? NSWorkspace.shared.icon(for: .applicationBundle)
        write(Preview(icon: icon), scale: 2, to: "preview.png")
    }
}
