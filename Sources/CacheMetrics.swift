import Foundation

struct CacheMetrics {
    private(set) var reads = 0, writes = 0, pricedReads = 0, pricedWrites = 0
    private(set) var unverified = 0, fallback = 0, missing = 0
    private(set) var readDelta = 0.0, writeDelta = 0.0
    private var volume = 0.0, covered = 0.0

    var coverage: Double? { volume > 0 ? covered / volume : nil }
    var delta: Double? { covered > 0 ? readDelta + writeDelta : nil }

    mutating func add(_ row: Entry, rate: [Double]?, source: PriceSource) {
        let read = max(0, row.tokens[2]), write = max(0, row.tokens[3])
        guard read > 0 || write > 0 else { return }
        reads = clampedAdd(reads, read)
        writes = clampedAdd(writes, write)
        // Keep the ratio meaningful even when the displayed counts saturate.
        volume += Double(read) + Double(write)
        let r = row.verifiedRead, w = row.verifiedWrite
        unverified = clampedAdd(unverified, clampedAdd(read - r, write - w))
        guard r > 0 || w > 0 else { return }
        if source == .fallback {
            fallback = clampedAdd(fallback, clampedAdd(r, w))
            return
        }
        guard let rate, rate.count == 4, source != .missing else {
            missing = clampedAdd(missing, clampedAdd(r, w))
            return
        }
        // A zero in a reference table can be a placeholder. An explicit override is authoritative.
        let custom = source == .custom || source == .inheritedCustom
        let pricedRead = custom || (rate[0] > 0 && rate[2] > 0) ? r : 0
        let pricedWrite = custom || (rate[0] > 0 && rate[3] > 0) ? w : 0
        missing = clampedAdd(missing, clampedAdd(r - pricedRead, w - pricedWrite))
        pricedReads = clampedAdd(pricedReads, pricedRead)
        pricedWrites = clampedAdd(pricedWrites, pricedWrite)
        covered += Double(pricedRead) + Double(pricedWrite)
        readDelta += Double(pricedRead) * (rate[0] - rate[2]) / 1_000_000
        writeDelta += Double(pricedWrite) * (rate[0] - rate[3]) / 1_000_000
    }
}
