// Add to an iOS Metal test target. Use one recorder per run and per presentation stream.
import Foundation
import Metal

@available(iOS 10.3, macOS 10.15.4, *)
final class PulseLabFrames: @unchecked Sendable {
    enum RecordingError: Error {
        case waitingForCallbacks(Int), tooManyFrames, insufficientData, invalidTimestamp, fileTooLarge
    }

    private let lock = NSLock()
    private var stamps = [TimeInterval]()
    private var pending = 0
    private var sealed = false
    private var overflow = false
    private var skipped = 0

    /// Before requesting presentation, call exactly once on each drawable that will be presented.
    func observe(_ drawable: MTLDrawable) {
        lock.lock()
        guard !sealed else { lock.unlock(); return }
        guard stamps.count + pending < 1_000_001 else {
            overflow = true
            lock.unlock()
            return
        }
        pending += 1
        lock.unlock()
        drawable.addPresentedHandler { [weak self] frame in
            self?.record(frame.presentedTime)
        }
    }

    private func record(_ stamp: TimeInterval) {
        lock.lock()
        defer { lock.unlock() }
        pending -= 1
        if stamp.isFinite && stamp > 0 {
            stamps.append(stamp)
        } else {
            skipped += 1
        }
    }

    /// Call off the render thread. Stops accepting drawables. Retry later if callbacks are pending.
    /// Returns the number of callbacks with no valid presentation. Never overwrites an existing file.
    @discardableResult
    func finish(to url: URL) throws -> Int {
        lock.lock()
        sealed = true
        let (waiting, exceeded, times, ignored) = (pending, overflow, stamps, skipped)
        lock.unlock()
        guard !exceeded else { throw RecordingError.tooManyFrames }
        guard waiting == 0 else { throw RecordingError.waitingForCallbacks(waiting) }
        let bytes = try Self.csv(times)
        try bytes.write(to: url, options: .withoutOverwriting)
        return ignored
    }

    static func csv(_ values: [TimeInterval]) throws -> Data {
        // Callbacks may be delivered out of order. Only actual presentation timestamps are used.
        guard values.count <= 1_000_001 else { throw RecordingError.tooManyFrames }
        guard values.allSatisfy({ $0.isFinite && $0 > 0 }) else { throw RecordingError.invalidTimestamp }
        let sorted = values.sorted()
        guard sorted.count > 1, let origin = sorted.first else { throw RecordingError.insufficientData }
        var text = "present_s\n0\n"
        var previous: Int64 = 0
        for stamp in sorted.dropFirst() {
            let elapsed = stamp - origin
            guard elapsed.isFinite && elapsed > 0 && elapsed <= 1e9 else {
                throw RecordingError.invalidTimestamp
            }
            let ns = Int64((elapsed * 1e9).rounded())
            guard (1_000...3_600_000_000_000).contains(ns - previous) else {
                throw RecordingError.invalidTimestamp
            }
            text += "\(ns / 1_000_000_000)." + String(String(ns % 1_000_000_000 + 1_000_000_000).dropFirst()) + "\n"
            previous = ns
        }
        let bytes = Data(text.utf8)
        guard bytes.count <= 16 * 1024 * 1024 else { throw RecordingError.fileTooLarge }
        return bytes
    }
}
