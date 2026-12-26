// Read the AmneziaVPN window crop locally. No network, logs or persistent images.
import Foundation
import Vision

struct Label: Encodable {
    let text: String
    let x: Int
    let y: Int
}

let image = URL(fileURLWithPath: CommandLine.arguments[1])
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.usesLanguageCorrection = false
request.recognitionLanguages = ["en-US"]
let handler = VNImageRequestHandler(url: image, options: [:])
try handler.perform([request])
let labels: [Label] = (request.results ?? []).compactMap { observation in
    guard let text = observation.topCandidates(1).first?.string else { return nil }
    return Label(text: text, x: Int(observation.boundingBox.midX * 390),
                 y: Int((1 - observation.boundingBox.midY) * 740))
}
print(String(decoding: try JSONEncoder().encode(labels), as: UTF8.self))
