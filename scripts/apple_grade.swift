// Grade raw BGRA frames from stdin with Apple's auto adjustments, chosen once from a reference frame of the shot
// Usage: apple_grade <reference image> <strength 0...1>
import CoreImage
import Foundation

let arguments = CommandLine.arguments
guard arguments.count == 3, let strength = Double(arguments[2]),
      let reference = CIImage(contentsOf: URL(fileURLWithPath: arguments[1]))
else {
    fatalError("Usage: apple_grade <reference image> <strength 0...1>")
}

let width = Int(reference.extent.width)
let height = Int(reference.extent.height)
let rowBytes = width * 4
let frameSize = rowBytes * height
let filters = reference.autoAdjustmentFilters(options: [.redEye: false])
let colorSpace = CGColorSpace(name: CGColorSpace.sRGB)!
let context = CIContext()
FileHandle.standardError.write(Data((filters.map(\.name).joined(separator: ", ") + "\n").utf8))

var input = [UInt8](repeating: 0, count: frameSize)
var output = [UInt8](repeating: 0, count: frameSize)
while fread(&input, 1, frameSize, stdin) == frameSize {
    autoreleasepool {
        let original = CIImage(
            bitmapData: Data(input), bytesPerRow: rowBytes, size: CGSize(width: width, height: height),
            format: .BGRA8, colorSpace: colorSpace)
        var adjusted = original
        for filter in filters {
            filter.setValue(adjusted, forKey: kCIInputImageKey)
            adjusted = filter.outputImage ?? adjusted
        }
        let mixed = original.applyingFilter(
            "CIDissolveTransition", parameters: [kCIInputTargetImageKey: adjusted, kCIInputTimeKey: strength])
        context.render(
            mixed, toBitmap: &output, rowBytes: rowBytes, bounds: original.extent, format: .BGRA8,
            colorSpace: colorSpace)
    }
    fwrite(&output, 1, frameSize, stdout)
}
