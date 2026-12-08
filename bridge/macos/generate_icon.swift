import AppKit
import CoreGraphics
import Foundation

// Generates a full macOS .iconset (16..1024 Retina) for BeeBridge.app in Black-Gold Carbon SHD style.

let outIconsetPath = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "AppIcon.iconset"
let fm = FileManager.default
try? fm.removeItem(atPath: outIconsetPath)
try fm.createDirectory(atPath: outIconsetPath, withIntermediateDirectories: true)

func superellipsePath(in rect: CGRect, n: CGFloat = 4.6, steps: Int = 240) -> CGPath {
    let path = CGMutablePath()
    let a = rect.width * 0.5
    let b = rect.height * 0.5
    let cx = rect.midX
    let cy = rect.midY
    let exp = 2.0 / n

    for i in 0...steps {
        let t = (CGFloat(i) / CGFloat(steps)) * (2.0 * .pi)
        let ct = cos(t)
        let st = sin(t)
        let x = cx + a * (ct >= 0 ? 1 : -1) * pow(abs(ct), exp)
        let y = cy + b * (st >= 0 ? 1 : -1) * pow(abs(st), exp)
        if i == 0 {
            path.move(to: CGPoint(x: x, y: y))
        } else {
            path.addLine(to: CGPoint(x: x, y: y))
        }
    }
    path.closeSubpath()
    return path
}

func hexPolygonPath(center: CGPoint, radius: CGFloat, rotationOffset: CGFloat = .pi / 6.0) -> CGPath {
    let p = CGMutablePath()
    for i in 0..<6 {
        let angle = (CGFloat.pi / 3.0) * CGFloat(i) + rotationOffset
        let pt = CGPoint(x: center.x + radius * cos(angle), y: center.y + radius * sin(angle))
        if i == 0 { p.move(to: pt) } else { p.addLine(to: pt) }
    }
    p.closeSubpath()
    return p
}

func renderIcon(pixelSize: Int) -> Data {
    let s = CGFloat(pixelSize)
    let colorSpace = CGColorSpace(name: CGColorSpace.sRGB)!
    let ctx = CGContext(
        data: nil,
        width: pixelSize,
        height: pixelSize,
        bitsPerComponent: 8,
        bytesPerRow: 0,
        space: colorSpace,
        bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
    )!

    ctx.setAllowsAntialiasing(true)
    ctx.setShouldAntialias(true)
    ctx.interpolationQuality = .high

    // Normalize coordinate system to 1024 x 1024
    let scale = s / 1024.0
    ctx.scaleBy(x: scale, y: scale)

    let center = CGPoint(x: 512, y: 512)
    // Standard Apple macOS Big Sur / Tahoe 824x824 squircle grid inside 1024x1024
    let bodyRect = CGRect(x: 100, y: 100, width: 824, height: 824)
    let squircle = superellipsePath(in: bodyRect, n: 4.6)

    // 1. Subtle outer drop shadow for Dock presence
    ctx.saveGState()
    ctx.setShadow(
        offset: CGSize(width: 0, height: -14),
        blur: 28,
        color: CGColor(srgbRed: 0, green: 0, blue: 0, alpha: 0.48)
    )
    ctx.addPath(squircle)
    ctx.setFillColor(CGColor(srgbRed: 14 / 255, green: 14 / 255, blue: 17 / 255, alpha: 1.0))
    ctx.fillPath()
    ctx.restoreGState()

    // 2. Clip interior to Squircle
    ctx.saveGState()
    ctx.addPath(squircle)
    ctx.clip()

    // Base obsidian carbon vertical gradient (top slightly warmer slate-carbon -> bottom deep #09090b)
    let bgGrad = CGGradient(
        colorsSpace: colorSpace,
        colors: [
            CGColor(srgbRed: 26 / 255, green: 26 / 255, blue: 31 / 255, alpha: 1.0),
            CGColor(srgbRed: 11 / 255, green: 11 / 255, blue: 13 / 255, alpha: 1.0),
        ] as CFArray,
        locations: [0.0, 1.0]
    )!
    ctx.drawLinearGradient(
        bgGrad,
        start: CGPoint(x: 512, y: 924),
        end: CGPoint(x: 512, y: 100),
        options: []
    )

    // Warm SHD amber radial core aura
    let auraGrad = CGGradient(
        colorsSpace: colorSpace,
        colors: [
            CGColor(srgbRed: 245 / 255, green: 158 / 255, blue: 11 / 255, alpha: 0.20),
            CGColor(srgbRed: 245 / 255, green: 158 / 255, blue: 11 / 255, alpha: 0.04),
            CGColor(srgbRed: 245 / 255, green: 158 / 255, blue: 11 / 255, alpha: 0.0),
        ] as CFArray,
        locations: [0.0, 0.55, 1.0]
    )!
    ctx.drawRadialGradient(
        auraGrad,
        startCenter: center,
        startRadius: 20,
        endCenter: center,
        endRadius: 360,
        options: []
    )

    // Subtle background architectural honeycomb lattice (only at >= 64px so 16px stays ultra-crisp)
    if pixelSize >= 64 {
        let gridR: CGFloat = 88
        let dx = sqrt(3.0) * gridR
        let dy = 1.5 * gridR
        ctx.setStrokeColor(CGColor(srgbRed: 1, green: 1, blue: 1, alpha: 0.035))
        ctx.setLineWidth(3.0)
        for row in -4...4 {
            for col in -4...4 {
                let xOff = (abs(row) % 2 == 1) ? dx * 0.5 : 0
                let gx = center.x + CGFloat(col) * dx + xOff
                let gy = center.y + CGFloat(row) * dy
                let dist = hypot(gx - center.x, gy - center.y)
                if dist < 440 {
                    ctx.addPath(hexPolygonPath(center: CGPoint(x: gx, y: gy), radius: gridR * 0.94))
                    ctx.strokePath()
                }
            }
        }
    }

    // 3. Outer subtle architectural secondary containment hex ring
    if pixelSize >= 64 {
        ctx.addPath(hexPolygonPath(center: center, radius: 298))
        ctx.setStrokeColor(CGColor(srgbRed: 245 / 255, green: 158 / 255, blue: 11 / 255, alpha: 0.18))
        ctx.setLineWidth(6.0)
        ctx.strokePath()
    }

    // 4. Primary Hero Mark: Bold Precision Gold Hexagon + 3 Bridge Spokes + Glowing Inner Core Monolith
    let amberGrad = CGGradient(
        colorsSpace: colorSpace,
        colors: [
            CGColor(srgbRed: 253 / 255, green: 211 / 255, blue: 77 / 255, alpha: 1.0),  // #FDD34D top highlight
            CGColor(srgbRed: 245 / 255, green: 158 / 255, blue: 11 / 255, alpha: 1.0),  // #F59E0B mid gold
            CGColor(srgbRed: 217 / 255, green: 119 / 255, blue: 6 / 255, alpha: 1.0),   // #D97706 lower gold
        ] as CFArray,
        locations: [0.0, 0.52, 1.0]
    )!

    // Radial bridge conduits (3 Y-axes linking central core to outer hexagon vertices — symbolizes "Bridge")
    let spokeAngles: [CGFloat] = [.pi / 2.0, .pi / 2.0 + 2.0 * .pi / 3.0, .pi / 2.0 + 4.0 * .pi / 3.0]
    let spokePath = CGMutablePath()
    for ang in spokeAngles {
        spokePath.move(to: CGPoint(x: center.x + 86 * cos(ang), y: center.y + 86 * sin(ang)))
        spokePath.addLine(to: CGPoint(x: center.x + 216 * cos(ang), y: center.y + 216 * sin(ang)))
    }
    ctx.saveGState()
    ctx.addPath(spokePath)
    ctx.setLineWidth(pixelSize < 32 ? 36 : 26)
    ctx.setLineCap(.round)
    ctx.replacePathWithStrokedPath()
    ctx.clip()
    ctx.drawLinearGradient(
        amberGrad,
        start: CGPoint(x: 512, y: 760),
        end: CGPoint(x: 512, y: 264),
        options: []
    )
    ctx.restoreGState()

    // Outer primary hexagon frame (stroked with gradient)
    ctx.saveGState()
    ctx.addPath(hexPolygonPath(center: center, radius: 228))
    ctx.setLineWidth(pixelSize < 32 ? 56 : 44)
    ctx.setLineJoin(.round)
    ctx.replacePathWithStrokedPath()
    ctx.clip()
    ctx.drawLinearGradient(
        amberGrad,
        start: CGPoint(x: 512, y: 760),
        end: CGPoint(x: 512, y: 264),
        options: []
    )
    ctx.restoreGState()

    // Central solid hexagonal core monolith
    ctx.saveGState()
    ctx.setShadow(
        offset: .zero,
        blur: 24,
        color: CGColor(srgbRed: 245 / 255, green: 158 / 255, blue: 11 / 255, alpha: 0.55)
    )
    ctx.addPath(hexPolygonPath(center: center, radius: 86))
    ctx.setFillColor(CGColor(srgbRed: 245 / 255, green: 158 / 255, blue: 11 / 255, alpha: 1.0))
    ctx.fillPath()
    ctx.restoreGState()

    ctx.saveGState()
    ctx.addPath(hexPolygonPath(center: center, radius: 86))
    ctx.clip()
    ctx.drawLinearGradient(
        amberGrad,
        start: CGPoint(x: 512, y: 610),
        end: CGPoint(x: 512, y: 414),
        options: []
    )
    ctx.restoreGState()

    // Crisp dark center pin inside core for precision depth
    ctx.addPath(hexPolygonPath(center: center, radius: 28))
    ctx.setFillColor(CGColor(srgbRed: 13 / 255, green: 13 / 255, blue: 16 / 255, alpha: 1.0))
    ctx.fillPath()

    ctx.restoreGState() // end squircle clip

    // 5. Fine metallic rim highlight around the squircle edge (separates dark icon from dark Dock)
    ctx.saveGState()
    let rimRect = bodyRect.insetBy(dx: 3, dy: 3)
    ctx.addPath(superellipsePath(in: rimRect, n: 4.6))
    ctx.setLineWidth(5.5)
    ctx.replacePathWithStrokedPath()
    ctx.clip()
    let rimGrad = CGGradient(
        colorsSpace: colorSpace,
        colors: [
            CGColor(srgbRed: 1, green: 1, blue: 1, alpha: 0.22),
            CGColor(srgbRed: 245 / 255, green: 158 / 255, blue: 11 / 255, alpha: 0.16),
            CGColor(srgbRed: 1, green: 1, blue: 1, alpha: 0.05),
        ] as CFArray,
        locations: [0.0, 0.5, 1.0]
    )!
    ctx.drawLinearGradient(
        rimGrad,
        start: CGPoint(x: 512, y: 924),
        end: CGPoint(x: 512, y: 100),
        options: []
    )
    ctx.restoreGState()

    let cgImg = ctx.makeImage()!
    let rep = NSBitmapImageRep(cgImage: cgImg)
    return rep.representation(using: .png, properties: [:])!
}

let specs: [(String, Int)] = [
    ("icon_16x16.png", 16),
    ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32),
    ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128),
    ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256),
    ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512),
    ("icon_512x512@2x.png", 1024),
]

for (name, px) in specs {
    let data = renderIcon(pixelSize: px)
    let fileURL = URL(fileURLWithPath: outIconsetPath).appendingPathComponent(name)
    try data.write(to: fileURL)
}
