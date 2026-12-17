// 生成 App 图标：Wane 的深色 squircle 底 + 白色月牙 + 柔和光晕
//
// 用法：swiftc make_icon.swift -o /tmp/make_icon && /tmp/make_icon
// 产物：native/AppIcon.iconset/（再由 iconutil 打成 AppIcon.icns，见 build.sh）
//
// 设计：macOS 26 squircle（连续曲率），1024×1024 画布，内容 824×824 居中。
// 月牙由两个相交圆（外圆减去偏右上方的内圆）得到，外圆与内圆交点即月牙两端尖角。

import AppKit
import SwiftUI

let baseDir = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
let iconsetDir = baseDir.appendingPathComponent("AppIcon.iconset")

let fm = FileManager.default
try? fm.removeItem(at: iconsetDir)
try fm.createDirectory(at: iconsetDir, withIntermediateDirectories: true)

func nsColor(_ hex: UInt32, _ alpha: CGFloat = 1) -> NSColor {
    NSColor(srgbRed: CGFloat((hex >> 16) & 0xFF) / 255,
            green: CGFloat((hex >> 8) & 0xFF) / 255,
            blue: CGFloat(hex & 0xFF) / 255,
            alpha: alpha)
}

func pointOnCircle(_ center: CGPoint, _ radius: CGFloat, _ angle: CGFloat) -> CGPoint {
    CGPoint(x: center.x + radius * cos(angle), y: center.y + radius * sin(angle))
}

// 两圆交点：外圆为月牙外缘，内圆向右上方偏移并减出月牙缺口。
func circleIntersections(_ c1: CGPoint, _ r1: CGFloat,
                         _ c2: CGPoint, _ r2: CGFloat) -> (CGPoint, CGPoint) {
    let dx = c2.x - c1.x
    let dy = c2.y - c1.y
    let d = sqrt(dx * dx + dy * dy)
    let a = (r1 * r1 - r2 * r2 + d * d) / (2 * d)
    let h = sqrt(max(0, r1 * r1 - a * a))
    let mid = CGPoint(x: c1.x + a * dx / d, y: c1.y + a * dy / d)
    let ox = -dy * h / d
    let oy = dx * h / d
    return (CGPoint(x: mid.x + ox, y: mid.y + oy),
            CGPoint(x: mid.x - ox, y: mid.y - oy))
}

// ---------- 画 1024×1024 ----------
let canvas = NSImage(size: NSSize(width: 1024, height: 1024))
canvas.lockFocus()
let ctx = NSGraphicsContext.current!.cgContext
ctx.setShouldAntialias(true)

let squircleRect = CGRect(x: 100, y: 100, width: 824, height: 824)
let squirclePath = Path(roundedRect: squircleRect, cornerRadius: 186,
                        style: .continuous).cgPath

// 外投影：先填充一遍 squircle 让阴影落在外面，再在裁剪区里画底色。
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -18), blur: 42,
              color: NSColor.black.withAlphaComponent(0.34).cgColor)
ctx.addPath(squirclePath)
ctx.setFillColor(nsColor(0x1E2024).cgColor)
ctx.fillPath()
ctx.restoreGState()

ctx.saveGState()
ctx.addPath(squirclePath)
ctx.clip()

// 底色：深灰垂直渐变
let bgGradient = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(),
                            colors: [nsColor(0x33353B).cgColor,
                                     nsColor(0x111214).cgColor] as CFArray,
                            locations: [0, 1])!
ctx.drawLinearGradient(bgGradient,
                       start: CGPoint(x: 512, y: 924),
                       end: CGPoint(x: 512, y: 100),
                       options: [])

// 顶部高光：白 8% 渐隐，模拟玻璃质感
let highlight = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(),
                           colors: [NSColor.white.withAlphaComponent(0.08).cgColor,
                                    NSColor.white.withAlphaComponent(0).cgColor] as CFArray,
                           locations: [0, 1])!
ctx.drawLinearGradient(highlight,
                       start: CGPoint(x: 512, y: 924),
                       end: CGPoint(x: 512, y: 460),
                       options: [])

// 月牙后方的柔和光晕
let glow = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(),
                      colors: [NSColor.white.withAlphaComponent(0.12).cgColor,
                               NSColor.white.withAlphaComponent(0.04).cgColor,
                               NSColor.white.withAlphaComponent(0).cgColor] as CFArray,
                      locations: [0, 0.5, 1])!
ctx.drawRadialGradient(glow,
                       startCenter: CGPoint(x: 498, y: 560), startRadius: 0,
                       endCenter: CGPoint(x: 498, y: 560), endRadius: 400,
                       options: [.drawsAfterEndLocation])

// 内侧描边：沿 squircle 内缘加一圈淡灰高光
ctx.addPath(squirclePath)
ctx.setStrokeColor(NSColor.white.withAlphaComponent(0.10).cgColor)
ctx.setLineWidth(6)
ctx.strokePath()
ctx.restoreGState()

// ---------- 白色月牙 ----------
let outerCenter = CGPoint(x: 521.6, y: 517.5)
let outerRadius: CGFloat = 263.4
let innerCenter = CGPoint(x: 615.9, y: 585.9)
let innerRadius: CGFloat = 214.1

let (tipA, tipB) = circleIntersections(outerCenter, outerRadius, innerCenter, innerRadius)
// 两个交点分别取为上方尖角（tipA）与右下方尖角（tipB）；挑 y 较大的作为起点。
let upperTip = tipA.y >= tipB.y ? tipA : tipB
let lowerTip = tipA.y >= tipB.y ? tipB : tipA

let outerStart = atan2(upperTip.y - outerCenter.y, upperTip.x - outerCenter.x)
let outerEnd = atan2(lowerTip.y - outerCenter.y, lowerTip.x - outerCenter.x)
let innerStart = atan2(lowerTip.y - innerCenter.y, lowerTip.x - innerCenter.x)
let innerEnd = atan2(upperTip.y - innerCenter.y, upperTip.x - innerCenter.x)

let moon = CGMutablePath()
moon.move(to: pointOnCircle(outerCenter, outerRadius, outerStart))
// 外缘沿逆时针绕过左侧与底部，到右下方尖角
moon.addArc(center: outerCenter, radius: outerRadius,
            startAngle: outerStart, endAngle: outerEnd, clockwise: false)
// 内缘沿顺时针从右下方尖角回到上方尖角，形成月牙缺口
moon.addArc(center: innerCenter, radius: innerRadius,
            startAngle: innerStart, endAngle: innerEnd, clockwise: true)
moon.closeSubpath()

// 柔和外发光 + 月牙基色
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -4), blur: 30,
              color: NSColor.white.withAlphaComponent(0.42).cgColor)
ctx.addPath(moon)
ctx.setFillColor(NSColor.white.withAlphaComponent(0.96).cgColor)
ctx.fillPath()
ctx.restoreGState()

// 月牙填充：顶部亮白到底部浅冷灰
ctx.saveGState()
ctx.addPath(moon)
ctx.clip()
let moonGradient = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(),
                              colors: [nsColor(0xFFFFFF).cgColor,
                                       nsColor(0xF2F4F7).cgColor,
                                       nsColor(0xD2D7DE).cgColor] as CFArray,
                              locations: [0, 0.55, 1])!
ctx.drawLinearGradient(moonGradient,
                       start: CGPoint(x: 470, y: 790),
                       end: CGPoint(x: 650, y: 260),
                       options: [])
ctx.restoreGState()

canvas.unlockFocus()

// ---------- 导出 iconset 全尺寸 ----------
// iconutil 要求的命名：每档 1x + @2x
let sizes: [(name: String, pixels: Int)] = [
    ("16x16", 16), ("16x16@2x", 32),
    ("32x32", 32), ("32x32@2x", 64),
    ("128x128", 128), ("128x128@2x", 256),
    ("256x256", 256), ("256x256@2x", 512),
    ("512x512", 512), ("512x512@2x", 1024),
]

for entry in sizes {
    let rep = NSBitmapImageRep(
        bitmapDataPlanes: nil, pixelsWide: entry.pixels, pixelsHigh: entry.pixels,
        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
        colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    rep.size = NSSize(width: entry.pixels, height: entry.pixels)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    canvas.draw(in: NSRect(x: 0, y: 0, width: entry.pixels, height: entry.pixels),
                from: NSRect(x: 0, y: 0, width: 1024, height: 1024),
                operation: .sourceOver, fraction: 1.0,
                respectFlipped: false,
                hints: [.interpolation: NSImageInterpolation.high.rawValue])
    NSGraphicsContext.restoreGraphicsState()
    let png = rep.representation(using: .png, properties: [:])!
    let out = iconsetDir.appendingPathComponent("icon_\(entry.name).png")
    try png.write(to: out)
    print("  icon_\(entry.name).png")
}

print("iconset 写入完成: \(iconsetDir.path)")
