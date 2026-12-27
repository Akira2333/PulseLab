import Foundation

@main
struct AppleFramesSmoke {
    static func main() throws {
        let data = try PulseLabFrames.csv([76.125, 76, 76.03125])
        precondition(String(decoding: data, as: UTF8.self) == "present_s\n0\n0.031250000\n0.125000000\n")
        do {
            _ = try PulseLabFrames.csv([1, 1])
            fatalError("Duplicate presentation accepted")
        } catch PulseLabFrames.RecordingError.invalidTimestamp {}
        print("Metal presentation CSV checks passed")
    }
}
