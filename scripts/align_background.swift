// Find how the background moves between consecutive raw BGRA frames from stdin, with Apple's Vision image registration
// Usage: align_background <frame width> <frame height>
// Prints one line per pair of frames: the nine numbers, row by row, of the matrix that takes a pixel of the earlier
// frame to its place in the later one, y going down, or "none" when the frames do not match
import CoreVideo
import Foundation
import Vision
import simd

let sizes = CommandLine.arguments.dropFirst().compactMap(Int.init)
guard sizes.count == 2 else {
    fatalError("Usage: align_background <frame width> <frame height>")
}

let width = sizes[0]
let height = sizes[1]
let frameSize = width * height * 4
// Vision counts y from the bottom
let flip = simd_float3x3(rows: [
    SIMD3(1, 0, 0), SIMD3(0, -1, Float(height)), SIMD3(0, 0, 1),
])

func readFrame() -> CVPixelBuffer? {
    var bytes = [UInt8](repeating: 0, count: frameSize)
    guard fread(&bytes, 1, frameSize, stdin) == frameSize else {
        return nil
    }

    var buffer: CVPixelBuffer?
    CVPixelBufferCreate(nil, width, height, kCVPixelFormatType_32BGRA, nil, &buffer)
    guard let buffer else {
        fatalError("No memory for a \(width)x\(height) frame")
    }

    CVPixelBufferLockBaseAddress(buffer, [])
    let rowBytes = CVPixelBufferGetBytesPerRow(buffer)
    bytes.withUnsafeBytes { source in
        for row in 0..<height {
            memcpy(
                CVPixelBufferGetBaseAddress(buffer)! + row * rowBytes, source.baseAddress! + row * width * 4, width * 4)
        }
    }
    CVPixelBufferUnlockBaseAddress(buffer, [])
    return buffer
}

var earlier = readFrame()
while let first = earlier, let second = readFrame() {
    autoreleasepool {
        let request = VNHomographicImageRegistrationRequest(targetedCVPixelBuffer: first)
        try? VNImageRequestHandler(cvPixelBuffer: second).perform([request])
        if let observation = request.results?.first as? VNImageHomographicAlignmentObservation {
            let matrix = flip * observation.warpTransform * flip
            let numbers = (0..<3).flatMap { row in (0..<3).map { column in matrix[column][row] } }
            print(numbers.map { String($0) }.joined(separator: " "))
        } else {
            print("none")
        }
    }
    earlier = second
}
