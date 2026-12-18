// 详情里趋势行的迷你曲线。不依赖 AppKit，方便单独自测。
//
// 数值按时间升序传入，按最小/最大值归一化到 0...1。视图是翻转坐标
// （y=0 在顶部），所以值越大 y 越小，曲线向上走。

import Foundation

struct TrendChartPoint: Equatable {
    var x: Double
    var y: Double
}

enum TrendChartLayout {
    /// 与 MenuDetailLayout.defaultMeterPoints 相同的轨宽。
    static let defaultWidth: Double = 112
    static let defaultHeight: Double = 12
    static let minPointCount = 2

    /// 过滤非有限值并归一化。全相等时画中线；没有有效值时返回空。
    static func normalized(_ values: [Double]) -> [Double] {
        let valid = values.filter { $0.isFinite }
        guard let minimum = valid.min(), let maximum = valid.max() else { return [] }
        if maximum == minimum {
            return valid.map { _ in 0.5 }
        }
        let span = maximum - minimum
        return valid.map { min(1, max(0, ($0 - minimum) / span)) }
    }

    /// 把归一化后的点映射到 width × height（含 inset）内。
    /// 少于 2 个有效点、或宽高非正时不返回曲线。
    static func points(
        values: [Double],
        width: Double,
        height: Double,
        inset: Double = 0
    ) -> [TrendChartPoint] {
        let normalizedValues = normalized(values)
        let count = normalizedValues.count
        guard count >= minPointCount, width.isFinite, height.isFinite,
              width > 0, height > 0 else { return [] }
        let pad = max(0, min(inset.isFinite ? inset : 0, min(width, height) / 2))
        let usableWidth = max(0, width - pad * 2)
        let usableHeight = max(0, height - pad * 2)
        let step = usableWidth / Double(count - 1)
        return normalizedValues.enumerated().map { index, value in
            TrendChartPoint(
                x: pad + step * Double(index),
                y: pad + (1 - value) * usableHeight)
        }
    }
}
