// 不编进 App。本机：
// swiftc -parse-as-library -o /tmp/trend-chart-layout-test \
//   native/TrendChartLayout.swift native/TrendChartLayoutSelfTest.swift \
//   && /tmp/trend-chart-layout-test

import Foundation

private struct TrendChartLayoutTestFailure: Error, CustomStringConvertible {
    let description: String
}

private func expect(_ condition: Bool, _ message: String) throws {
    if !condition {
        throw TrendChartLayoutTestFailure(description: message)
    }
}

@main
struct TrendChartLayoutSelfTestMain {
    static func main() {
        do {
            try run()
            print("trend chart layout self-test ok")
        } catch {
            fputs("\(error)\n", stderr)
            exit(1)
        }
    }

    private static func run() throws {
        try expect(TrendChartLayout.normalized([]).isEmpty, "空输入应没有曲线")
        try expect(TrendChartLayout.normalized([Double.nan, .infinity]).isEmpty,
                   "非有限值应被过滤")
        try expect(TrendChartLayout.normalized([5]) == [0.5], "单点应归一化到中线")
        try expect(TrendChartLayout.normalized([3, 3, 3]) == [0.5, 0.5, 0.5],
                   "全相等应画中线")
        try expect(TrendChartLayout.normalized([10, 20, 30]) == [0, 0.5, 1],
                   "线性归一化结果不对")
        try expect(TrendChartLayout.normalized([20, Double.nan, 10]) == [1, 0],
                   "中间非法值应过滤并保持其余缩放")

        try expect(TrendChartLayout.points(values: [], width: 112, height: 12).isEmpty,
                   "没有数据不返回曲线")
        try expect(TrendChartLayout.points(values: [10], width: 112, height: 12).isEmpty,
                   "单个点不画曲线")
        try expect(TrendChartLayout.points(values: [1, 2], width: 0, height: 12).isEmpty,
                   "宽度为 0 不画曲线")
        try expect(TrendChartLayout.points(values: [1, 2], width: 112, height: -1).isEmpty,
                   "高度为负不画曲线")

        let rising = TrendChartLayout.points(
            values: [10, 20, 30], width: 112, height: 12, inset: 1)
        try expect(rising.count == 3, "三个点都应映射")
        try expect(rising[0].x == 1 && rising[2].x == 111,
                   "x 应从内缩左缘铺到内缩右缘：\(rising)")
        try expect(rising[0].y == 11 && rising[1].y == 6 && rising[2].y == 1,
                   "值越大在翻转坐标里越靠上：\(rising)")

        let flat = TrendChartLayout.points(
            values: [5, 5, 5], width: 112, height: 12, inset: 2)
        try expect(flat.count == 3 && flat.allSatisfy { $0.y == 6 },
                   "全相等应落在竖直中线：\(flat)")
        try expect(flat[0].x == 2 && flat[2].x == 110,
                   "内缩应按 inset 生效：\(flat)")

        let falling = TrendChartLayout.points(
            values: [30, 20, 10], width: 100, height: 20)
        try expect(falling[0].y < falling[1].y && falling[1].y < falling[2].y,
                   "下降趋势 y 应逐渐变大：\(falling)")
        let clampedInset = TrendChartLayout.points(
            values: [1, 2], width: 10, height: 6, inset: 50)
        try expect(clampedInset.count == 2
                   && clampedInset.allSatisfy { $0.x >= 0 && $0.x <= 10 && $0.y >= 0 && $0.y <= 6 },
                   "过大的 inset 应被夹在范围内：\(clampedInset)")
        try expect(TrendChartLayout.defaultWidth == 112 && TrendChartLayout.defaultHeight == 12,
                   "缺省曲线尺寸应和进度轨一致")
    }
}
