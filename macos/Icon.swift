import AppKit

// Keep every Dock size tied to the same artwork as the sidebar and chat.
guard let artwork = NSImage(contentsOfFile: "../web/public/jarvis.png") else {
    fatalError("Missing Jarvis artwork")
}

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
    graphics.imageInterpolation = .high
    artwork.draw(in: CGRect(x: 5, y: 3, width: 54, height: 54), from: .zero,
                 operation: .sourceOver, fraction: 1)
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
