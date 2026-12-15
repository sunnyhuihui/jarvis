// Offline Vision helper. Raw contents arrive on stdin, never as a path or URL.
import CoreGraphics
import Foundation
import ImageIO
import Vision

enum Failure: Error { case input, size, page, limit }

func readText(_ image: CGImage, orientation: CGImagePropertyOrientation = .up) throws -> String {
    guard image.height > 0, image.width <= 40_000_000 / image.height else { throw Failure.size }
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["zh-Hans", "en-US"]
    request.usesLanguageCorrection = false
    try VNImageRequestHandler(cgImage: image, orientation: orientation).perform([request])
    return (request.results ?? []).compactMap {
        $0.topCandidates(1).first?.string
    }.joined(separator: "\n")
}

func render(_ page: CGPDFPage) throws -> CGImage {
    let rect = page.getBoxRect(.cropBox)
    guard rect.width.isFinite, rect.height.isFinite, rect.width > 0, rect.height > 0 else {
        throw Failure.page
    }
    let rotated = page.rotationAngle % 180 != 0
    let scale = min(3.0, 2400.0 / max(rect.width, rect.height))
    let width = Int(ceil((rotated ? rect.height : rect.width) * scale))
    let height = Int(ceil((rotated ? rect.width : rect.height) * scale))
    guard let ctx = CGContext(data: nil, width: width, height: height,
                              bitsPerComponent: 8, bytesPerRow: 0,
                              space: CGColorSpaceCreateDeviceRGB(),
                              bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { throw Failure.page }
    let frame = CGRect(x: 0, y: 0, width: width, height: height)
    ctx.setFillColor(CGColor(gray: 1, alpha: 1))
    ctx.fill(frame)
    ctx.concatenate(page.getDrawingTransform(.cropBox, rect: frame, rotate: 0, preserveAspectRatio: true))
    ctx.drawPDFPage(page)
    guard let image = ctx.makeImage() else { throw Failure.page }
    return image
}

func recognize(_ input: Data, pages: [Int]) throws -> [String: String] {
    if pages.isEmpty {
        guard let source = CGImageSourceCreateWithData(input as CFData, nil),
              let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { throw Failure.input }
        let meta = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [String: Any]
        let orientation = meta?[kCGImagePropertyOrientation as String] as? UInt32 ?? 1
        return ["1": try readText(image, orientation: CGImagePropertyOrientation(rawValue: orientation) ?? .up)]
    }
    guard let provider = CGDataProvider(data: input as CFData),
          let pdf = CGPDFDocument(provider), !pdf.isEncrypted, pdf.numberOfPages <= 300,
          pages.count <= 50 else { throw Failure.input }
    var texts = [String: String]()
    var count = 0
    for number in pages {
        texts[String(number)] = try autoreleasepool {
            guard number > 0, let page = pdf.page(at: number) else { throw Failure.page }
            let text = try readText(render(page))
            count += text.utf8.count
            guard count <= 4_000_000 else { throw Failure.limit }
            return text
        }
    }
    return texts
}

do {
    let input = FileHandle.standardInput.readDataToEndOfFile()
    guard input.count <= 20 * 1024 * 1024 else { throw Failure.size }
    let result = try recognize(input, pages: CommandLine.arguments.dropFirst().compactMap { Int($0) })
    FileHandle.standardOutput.write(try JSONEncoder().encode(result))
} catch {
    exit(2)
}
