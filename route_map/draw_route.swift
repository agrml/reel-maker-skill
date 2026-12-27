// Draw a route on an Apple map and move a dot along it, one raw BGRA frame per position, to stdout
// Usage: draw_route <task.json>
// The task: width, height, style (satellite or standard), points [[latitude, longitude], ...], positions (for every
// frame a place on the route, 2.5 is halfway between the third and the fourth point), marks (positions to number)
import AppKit
import MapKit

struct Task: Decodable {
    let width: Int
    let height: Int
    let style: String
    let points: [[Double]]
    let positions: [Double]
    let marks: [Double]
}

guard CommandLine.arguments.count == 2,
    let data = FileManager.default.contents(atPath: CommandLine.arguments[1])
else {
    fatalError("Usage: draw_route <task.json>")
}

let task = try JSONDecoder().decode(Task.self, from: data)
let size = CGSize(width: task.width, height: task.height)
// Share of the frame kept free on every side of the route
let margin = 0.12
let smallestSideMeters = 500.0
let lineWidth = min(size.width, size.height) / 110
let routeColor = CGColor(red: 1, green: 0.27, blue: 0.12, alpha: 1)

func getMapRect(coordinates: [CLLocationCoordinate2D]) -> MKMapRect {
    let bounds = coordinates.map { MKMapRect(origin: MKMapPoint($0), size: MKMapSize(width: 0, height: 0)) }
        .reduce(MKMapRect.null) { $0.union($1) }
    let smallest = smallestSideMeters * MKMapPointsPerMeterAtLatitude(coordinates[0].latitude)
    var width = max(bounds.width, smallest) / (1 - 2 * margin)
    var height = max(bounds.height, smallest) / (1 - 2 * margin)
    let ratio = Double(size.width / size.height)
    if width / height < ratio {
        width = height * ratio
    } else {
        height = width / ratio
    }
    return MKMapRect(x: bounds.midX - width / 2, y: bounds.midY - height / 2, width: width, height: height)
}

func takeSnapshot(coordinates: [CLLocationCoordinate2D]) -> MKMapSnapshotter.Snapshot {
    let options = MKMapSnapshotter.Options()
    options.mapRect = getMapRect(coordinates: coordinates)
    options.size = size
    options.preferredConfiguration =
        task.style == "satellite"
        ? MKHybridMapConfiguration(elevationStyle: .realistic) : MKStandardMapConfiguration(elevationStyle: .realistic)
    options.appearance = NSAppearance(named: .aqua)
    var result: MKMapSnapshotter.Snapshot?
    var failure: Error?
    let isReady = DispatchSemaphore(value: 0)
    MKMapSnapshotter(options: options).start(with: .global()) { snapshot, error in
        result = snapshot
        failure = error
        isReady.signal()
    }
    guard isReady.wait(timeout: .now() + 60) == .success, let result else {
        FileHandle.standardError.write(
            Data("No map from Apple Maps, is the Mac online? \(failure?.localizedDescription ?? "timed out")\n".utf8))
        exit(1)
    }

    return result
}

func makeContext() -> CGContext {
    CGContext(
        data: nil, width: task.width, height: task.height, bitsPerComponent: 8, bytesPerRow: task.width * 4,
        space: CGColorSpace(name: CGColorSpace.sRGB)!,
        bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)!
}

func stroke(_ places: [CGPoint], in context: CGContext, color: CGColor, width: CGFloat) {
    context.setLineCap(.round)
    context.setLineJoin(.round)
    context.setStrokeColor(color)
    context.setLineWidth(width)
    context.addLines(between: places)
    context.strokePath()
}

func drawDot(at place: CGPoint, radius: CGFloat, in context: CGContext) {
    context.setShadow(offset: .zero, blur: radius * 0.8, color: CGColor(gray: 0, alpha: 0.7))
    context.setFillColor(CGColor(gray: 1, alpha: 1))
    context.fillEllipse(in: CGRect(x: place.x - radius, y: place.y - radius, width: radius * 2, height: radius * 2))
    context.setShadow(offset: .zero, blur: 0, color: nil)
    let inner = radius * 0.68
    context.setFillColor(routeColor)
    context.fillEllipse(in: CGRect(x: place.x - inner, y: place.y - inner, width: inner * 2, height: inner * 2))
}

func drawText(_ text: String, at place: CGPoint, size: CGFloat, isCentered: Bool, in context: CGContext) {
    let line = CTLineCreateWithAttributedString(
        NSAttributedString(
            string: text,
            attributes: [.font: NSFont.boldSystemFont(ofSize: size), .foregroundColor: NSColor.white]))
    let bounds = CTLineGetImageBounds(line, context)
    context.setShadow(offset: .zero, blur: size / 5, color: CGColor(gray: 0, alpha: 0.9))
    context.textPosition =
        isCentered ? CGPoint(x: place.x - bounds.width / 2, y: place.y - bounds.height / 2) : place
    CTLineDraw(line, context)
    context.setShadow(offset: .zero, blur: 0, color: nil)
}

let coordinates = task.points.map { CLLocationCoordinate2D(latitude: $0[0], longitude: $0[1]) }
let snapshot = takeSnapshot(coordinates: coordinates)
let route = coordinates.map { snapshot.point(for: $0) }

func getPlace(position: Double) -> CGPoint {
    let index = min(Int(position), route.count - 1)
    let next = min(index + 1, route.count - 1)
    let share = CGFloat(position - Double(index))
    return CGPoint(
        x: route[index].x + (route[next].x - route[index].x) * share,
        y: route[index].y + (route[next].y - route[index].y) * share)
}

func getPassedPlaces(from start: Double, to end: Double) -> [CGPoint] {
    let between = (Int(start) + 1..<max(Int(start) + 1, Int(end.rounded(.up)))).map { route[min($0, route.count - 1)] }
    return [getPlace(position: start)] + between + [getPlace(position: end)]
}

// Everything that stays: the map, the whole route in white, and over it the part that is already driven
let canvas = makeContext()
canvas.draw(snapshot.image.cgImage(forProposedRect: nil, context: nil, hints: nil)!, in: CGRect(origin: .zero, size: size))
stroke(route, in: canvas, color: CGColor(gray: 0, alpha: 0.55), width: lineWidth * 1.5)
stroke(route, in: canvas, color: CGColor(gray: 1, alpha: 0.9), width: lineWidth * 0.8)
drawText(
    "Apple Maps", at: CGPoint(x: lineWidth * 2, y: lineWidth * 2), size: lineWidth * 2.2, isCentered: false, in: canvas)
for (index, mark) in task.marks.enumerated() {
    drawDot(at: getPlace(position: mark), radius: lineWidth * 2.6, in: canvas)
    drawText(
        String(index + 1), at: getPlace(position: mark), size: lineWidth * 2.4, isCentered: true, in: canvas)
}

let frame = makeContext()
let frameSize = task.width * task.height * 4
var driven = 0.0
for position in task.positions {
    if position > driven {
        stroke(getPassedPlaces(from: driven, to: position), in: canvas, color: routeColor, width: lineWidth)
        driven = position
    }
    memcpy(frame.data!, canvas.data!, frameSize)
    if task.marks.isEmpty {
        drawDot(at: getPlace(position: position), radius: lineWidth * 2.2, in: frame)
    }
    guard fwrite(frame.data!, 1, frameSize, stdout) == frameSize else {
        exit(1)
    }
}
