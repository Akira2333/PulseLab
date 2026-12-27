import AppKit
let directory = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
for size in [16,32,128,256,512] {
    for scale in [1,2] {
        let d = size * scale
        let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: d, pixelsHigh: d,
            bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
            colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
        let transform = NSAffineTransform()
        transform.scale(by: CGFloat(d)/512)
        transform.concat()
        let tile = NSBezierPath(roundedRect: NSRect(x: 38, y: 38, width: 436, height: 436), xRadius: 100, yRadius: 100)
        NSGradient(starting: NSColor(calibratedRed: 0.035, green: 0.075, blue: 0.12, alpha: 1),
                   ending: NSColor(calibratedRed: 0.085, green: 0.19, blue: 0.235, alpha: 1))!.draw(in: tile, angle: 70)
        let line = NSBezierPath()
        line.move(to: NSPoint(x: 91,y: 258))
        for point in [(155,258),(201,365),(264,135),(319,323),(349,258),(421,258)] {
            line.line(to: NSPoint(x: point.0, y: point.1))
        }
        line.lineWidth = 34
        line.lineCapStyle = .round
        line.lineJoinStyle = .round
        NSColor(calibratedRed: 0.35, green: 0.9, blue: 0.73, alpha: 1).setStroke()
        line.stroke()
        NSGraphicsContext.restoreGraphicsState()
        let name = "icon_\(size)x\(size)" + (scale == 2 ? "@2x" : "") + ".png"
        try bitmap.representation(using: .png, properties: [:])!.write(to: directory.appendingPathComponent(name))
    }
}
