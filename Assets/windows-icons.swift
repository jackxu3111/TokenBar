import AppKit
for file in try FileManager.default.contentsOfDirectory(atPath: "Icons") where file.hasSuffix(".svg") {
    let image = NSImage(contentsOfFile: "Icons/" + file)!
    let canvas = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 64, pixelsHigh: 64,
        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
        colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: canvas)
    image.draw(in: NSRect(x: 0, y: 0, width: 64, height: 64))
    try canvas.representation(using: .png, properties: [:])!.write(to:
        URL(fileURLWithPath: "Windows/Icons/" + file.dropLast(4) + ".png"))
}
