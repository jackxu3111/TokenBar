import AppKit

let image = NSImage(contentsOfFile: "Assets/TokenBar.svg")!
let canvas = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 1024, pixelsHigh: 1024,
    bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
    colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: canvas)
image.draw(in: NSRect(x: 0, y: 0, width: 1024, height: 1024))
try canvas.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: "Assets/TokenBar.png"))
