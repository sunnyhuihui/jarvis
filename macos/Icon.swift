import AppKit

// Render the web client's 12-petal mark on a rounded macOS icon tile.
func render(size: Int, file: URL) throws {
    let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size,
        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
        colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    let graphics = NSGraphicsContext(bitmapImageRep: bitmap)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = graphics
    let context = graphics.cgContext
    let scale = CGFloat(size) / 64
    context.scaleBy(x: scale, y: scale)
    context.setShadow(offset: CGSize(width: 0, height: -scale), blur: scale * 1.5,
                      color: NSColor.black.withAlphaComponent(0.22).cgColor)
    NSColor.white.setFill()
    NSBezierPath(roundedRect: CGRect(x: 5, y: 5, width: 54, height: 54), xRadius: 12, yRadius: 12).fill()
    context.setShadow(offset: .zero, blur: 0, color: nil)
    context.translateBy(x: 32, y: 32)
    context.scaleBy(x: 1.23, y: 1.23)
    context.setFillColor(NSColor(srgbRed: 0.94, green: 0.39, blue: 0.21, alpha: 1).cgColor)
    for _ in 0..<12 {
        context.move(to: CGPoint(x: -3.5, y: 17.5))
        context.addQuadCurve(to: CGPoint(x: 3.5, y: 17.5), control: CGPoint(x: 0, y: 19))
        context.addLine(to: CGPoint(x: 1.7, y: 5.2))
        context.addLine(to: CGPoint(x: 0, y: 1.4))
        context.addLine(to: CGPoint(x: -1.7, y: 5.2))
        context.closePath()
        context.fillPath()
        context.rotate(by: .pi / 6)
    }
    NSGraphicsContext.restoreGraphicsState()
    try bitmap.representation(using: .png, properties: [:])!.write(to: file)
}

let folder = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
for points in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let suffix = scale == 2 ? "@2x" : ""
        let file = folder.appendingPathComponent("icon_\(points)x\(points)\(suffix).png")
        try render(size: points * scale, file: file)
    }
}
