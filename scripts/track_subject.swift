// Follow one object through raw BGRA frames from stdin with Apple's Vision object tracker
// Usage: track_subject <frame width> <frame height> <left> <top> <width> <height>, the box in shares of the first frame
// Prints one line per frame: <center x share> <center y share> <confidence>
import CoreVideo
import Foundation
import Vision

let numbers = CommandLine.arguments.dropFirst().compactMap(Double.init)
guard numbers.count == 6 else {
    fatalError("Usage: track_subject <frame width> <frame height> <left> <top> <width> <height>")
}

let width = Int(numbers[0])
let height = Int(numbers[1])
let frameSize = width * height * 4
let box = CGRect(x: numbers[2], y: 1 - numbers[3] - numbers[5], width: numbers[4], height: numbers[5])
let handler = VNSequenceRequestHandler()
var observation = VNDetectedObjectObservation(boundingBox: box)

var input = [UInt8](repeating: 0, count: frameSize)
while fread(&input, 1, frameSize, stdin) == frameSize {
    autoreleasepool {
        var buffer: CVPixelBuffer?
        CVPixelBufferCreate(nil, width, height, kCVPixelFormatType_32BGRA, nil, &buffer)
        guard let buffer else {
            fatalError("No memory for a \(width)x\(height) frame")
        }

        CVPixelBufferLockBaseAddress(buffer, [])
        let rowBytes = CVPixelBufferGetBytesPerRow(buffer)
        for row in 0..<height {
            input.withUnsafeBytes { source in
                _ = memcpy(
                    CVPixelBufferGetBaseAddress(buffer)! + row * rowBytes, source.baseAddress! + row * width * 4, width * 4)
            }
        }
        CVPixelBufferUnlockBaseAddress(buffer, [])

        let request = VNTrackObjectRequest(detectedObjectObservation: observation)
        request.trackingLevel = .accurate
        var confidence: Float = 0
        if (try? handler.perform([request], on: buffer)) != nil,
           let tracked = request.results?.first as? VNDetectedObjectObservation {
            observation = tracked
            confidence = tracked.confidence
        }
        let center = observation.boundingBox
        print(center.midX, 1 - center.midY, confidence)
    }
}
