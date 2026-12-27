import Foundation
import Vision

// One validated PNG on stdin. Never persist the image or recognized text.
let image = FileHandle.standardInput.readDataToEndOfFile()
guard !image.isEmpty && image.count <= 8 * 1024 * 1024 else { exit(2) }
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.usesLanguageCorrection = false
request.recognitionLanguages = ["zh-Hans", "en-US"]
do {
    try VNImageRequestHandler(data: image, options: [:]).perform([request])
    let text = (request.results ?? []).prefix(80).compactMap { $0.topCandidates(1).first?.string }
    FileHandle.standardOutput.write(try JSONEncoder().encode(text))
} catch { exit(1) }
