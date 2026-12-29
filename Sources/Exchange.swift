import SwiftUI

struct Quote: Codable {
    let date: String
    let base: String
    let quote: String
    let rate: Double

    static func parse(_ data: Data) throws -> Quote {
        let value = try JSONDecoder().decode(Quote.self, from: data)
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withFullDate]
        guard value.base == "USD", value.quote == "CNY", (1...20).contains(value.rate),
              let date = formatter.date(from: value.date), formatter.string(from: date) == value.date,
              date <= Date.now.addingTimeInterval(86400) else { throw URLError(.cannotParseResponse) }
        return value
    }
}

@MainActor @Observable final class Exchange {
    private let defaults: UserDefaults
    private(set) var quote: Quote?
    private(set) var failed = false
    private var fetching = false
    private var retryAfter = Date.distantPast
    var yuan: Bool { didSet { defaults.set(yuan, forKey: "showCNY") } }

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        yuan = defaults.bool(forKey: "showCNY")
        if let data = defaults.data(forKey: "usdCny") {
            quote = try? Quote.parse(data)
        }
    }

    var status: String {
        guard let quote else { return failed ? "汇率不可用 · 暂显美元" : "获取汇率中 · 暂显美元" }
        let rate = String(format: "%.4f", quote.rate)
        return (failed ? "缓存 · " : "") + "$1 = ¥\(rate) · \(quote.date)"
    }

    func money(_ usd: Double, unit: Bool = false) -> String {
        let rate = yuan ? quote?.rate : nil
        let value = usd * (rate ?? 1)
        let locale = Locale(identifier: rate == nil ? "en_US" : "zh_CN")
        let digits = unit ? 2...8 : 2...2
        return value.formatted(.currency(code: rate == nil ? "USD" : "CNY")
            .locale(locale).precision(.fractionLength(digits)))
    }

    static func download() async throws -> Data {
        let request = URLRequest(url: URL(string: "https://api.frankfurter.dev/v2/rate/USD/CNY")!,
                                 cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 10)
        let (data, response) = try await URLSession.shared.data(for: request)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
        return data
    }

    func refresh(force: Bool = false, fetch: () async throws -> Data = Exchange.download) async {
        guard !fetching else { return }
        if !force {
            guard Date.now >= retryAfter else { return }
            if quote != nil, let checked = defaults.object(forKey: "fxChecked") as? Date,
               (0..<21600).contains(Date.now.timeIntervalSince(checked)) { return }
        }
        fetching = true
        defer { fetching = false }
        do {
            let data = try await fetch()
            let value = try Quote.parse(data)
            guard value.date >= (quote?.date ?? "") else { throw URLError(.badServerResponse) }
            quote = value
            defaults.set(data, forKey: "usdCny")
            defaults.set(Date.now, forKey: "fxChecked")
            failed = false
            retryAfter = .distantPast
        } catch {
            failed = true
            retryAfter = Date.now.addingTimeInterval(600)
            defaults.removeObject(forKey: "fxChecked")
        }
    }
}
