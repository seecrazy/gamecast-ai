import AppKit
import ApplicationServices
import CoreGraphics
import Foundation
import ImageIO
import ScreenCaptureKit
import UniformTypeIdentifiers

struct Failure: Error {
    let message: String
    init(_ message: String) { self.message = message }
}

@main
struct Desktop {
    static func emit(_ fields: [String: Any]) throws {
        let data = try JSONSerialization.data(withJSONObject: fields)
        FileHandle.standardOutput.write(data)
    }

    static func requirePermissions() throws {
        guard CGPreflightScreenCaptureAccess() else {
            throw Failure("请在系统设置的隐私与安全性中允许屏幕录制，再重新运行。")
        }
        guard CGPreflightPostEventAccess() else {
            throw Failure("请在系统设置的隐私与安全性中允许辅助功能，再重新运行。")
        }
    }

    static func samePath(_ url: URL?, _ path: String) -> Bool {
        url?.resolvingSymlinksInPath().standardizedFileURL.path == path
    }

    static func topWindow(_ pid: pid_t) -> CGWindowID? {
        let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
        let windows = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] ?? []
        return windows.first {
            ($0[kCGWindowOwnerPID as String] as? Int32) == pid &&
            ($0[kCGWindowLayer as String] as? Int) == 0 &&
            ($0[kCGWindowAlpha as String] as? Double ?? 0) > 0
        }?[kCGWindowNumber as String] as? CGWindowID
    }

    static func foreground(_ app: NSRunningApplication, _ windowID: CGWindowID) throws {
        guard !app.isTerminated,
              NSWorkspace.shared.frontmostApplication?.processIdentifier == app.processIdentifier,
              topWindow(app.processIdentifier) == windowID else {
            throw Failure("目标游戏或窗口失去前台焦点，已停止游戏操作。")
        }
    }

    static func geometry(_ window: SCWindow) -> String {
        let frame = window.frame
        return [frame.minX, frame.minY, frame.width, frame.height].map { String(Double($0)) }.joined(separator: ",")
    }

    static func launch(_ path: String, _ title: String) async throws {
        try requirePermissions()
        let url = URL(fileURLWithPath: path)
        let config = NSWorkspace.OpenConfiguration()
        config.activates = true
        let app = try await NSWorkspace.shared.openApplication(at: url, configuration: config)
        guard samePath(app.bundleURL, path), let date = app.launchDate else {
            throw Failure("启动进程与目标 .app 不匹配。")
        }
        for _ in 0..<30 {
            let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true)
            let id = topWindow(app.processIdentifier)
            if let win = content.windows.first(where: {
                $0.windowID == id && $0.owningApplication?.processID == app.processIdentifier &&
                (title.isEmpty || $0.title == title) && $0.frame.width > 0 && $0.frame.height > 0
            }), NSWorkspace.shared.frontmostApplication?.processIdentifier == app.processIdentifier {
                try emit(["pid": app.processIdentifier, "date": date.timeIntervalSince1970,
                          "window": win.windowID, "geometry": geometry(win)])
                return
            }
            try await Task.sleep(nanoseconds: 200_000_000)
        }
        throw Failure("没有找到目标应用的前台游戏窗口，请检查窗口标题和桌面状态。")
    }

    static func capture(_ win: SCWindow, _ directory: String) async throws {
        let filter = SCContentFilter(desktopIndependentWindow: win)
        let config = SCStreamConfiguration()
        let scale = min(1, 1280 / win.frame.width, 720 / win.frame.height)
        config.width = max(1, Int(win.frame.width * scale))
        config.height = max(1, Int(win.frame.height * scale))
        config.ignoreShadowsSingleWindow = true
        config.showsCursor = false
        let image = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config)
        let folder = URL(fileURLWithPath: directory)
        let jpg = folder.appendingPathComponent("frame.jpg")
        guard let dest = CGImageDestinationCreateWithURL(jpg as CFURL, UTType.jpeg.identifier as CFString, 1, nil)
        else { throw Failure("创建截图失败。") }
        CGImageDestinationAddImage(dest, image, [kCGImageDestinationLossyCompressionQuality: 0.8] as CFDictionary)
        guard CGImageDestinationFinalize(dest) else { throw Failure("写入截图失败。") }

        let width = 640, height = 360
        var rgba = [UInt8](repeating: 0, count: width * height * 4)
        try rgba.withUnsafeMutableBytes { bytes in
            guard let ctx = CGContext(data: bytes.baseAddress, width: width, height: height,
                bitsPerComponent: 8, bytesPerRow: width * 4, space: CGColorSpaceCreateDeviceRGB(),
                bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue | CGBitmapInfo.byteOrder32Big.rawValue)
            else { throw Failure("转换画面失败。") }
            let ratio = min(CGFloat(width) / CGFloat(image.width), CGFloat(height) / CGFloat(image.height))
            let w = CGFloat(image.width) * ratio, h = CGFloat(image.height) * ratio
            ctx.draw(image, in: CGRect(x: (CGFloat(width)-w)/2, y: (CGFloat(height)-h)/2, width: w, height: h))
        }
        var rgb = Data(count: width * height * 3)
        rgb.withUnsafeMutableBytes { out in
            let dst = out.bindMemory(to: UInt8.self)
            for i in 0..<(width * height) {
                dst[i*3] = rgba[i*4]
                dst[i*3+1] = rgba[i*4+1]
                dst[i*3+2] = rgba[i*4+2]
            }
        }
        try rgb.write(to: folder.appendingPathComponent("frame.rgb"))
    }

    static func act(_ app: NSRunningApplication, _ win: SCWindow, _ args: [String]) throws {
        let keys: [String: CGKeyCode] = [
            "a":0, "s":1, "d":2, "f":3, "h":4, "g":5, "z":6, "x":7, "c":8, "v":9,
            "b":11, "q":12, "w":13, "e":14, "r":15, "y":16, "t":17, "1":18, "2":19,
            "3":20, "4":21, "6":22, "5":23, "9":25, "7":26, "8":28, "0":29, "o":31,
            "u":32, "i":34, "p":35, "enter":36, "l":37, "j":38, "k":40, "n":45, "m":46,
            "tab":48, "space":49, "backspace":51, "escape":53, "f5":96, "f6":97, "f7":98,
            "f3":99, "f8":100, "f9":101, "f11":103, "f10":109, "f12":111, "f4":118,
            "f2":120, "f1":122, "left":123, "right":124, "down":125, "up":126
        ]
        let source = CGEventSource(stateID: .privateState)
        let down: CGEvent?, up: CGEvent?
        guard args.count >= 2, let delay = Int(args[1]), (0...1000).contains(delay) else {
            throw Failure("游戏操作持续时间无效。")
        }
        let action = args[0]
        if let code = keys[action] {
            down = CGEvent(keyboardEventSource: source, virtualKey: code, keyDown: true)
            up = CGEvent(keyboardEventSource: source, virtualKey: code, keyDown: false)
        } else if ["click", "move"].contains(action), args.count == 5,
                  let x = Double(args[2]), let y = Double(args[3]), ["left", "right"].contains(args[4]),
                  (0...1).contains(x), (0...1).contains(y) {
            let frame = win.frame
            let p = CGPoint(x: frame.minX + x * (frame.width - 1), y: frame.minY + y * (frame.height - 1))
            if action == "move" {
                try foreground(app, win.windowID)
                guard let event = CGEvent(mouseEventSource: source, mouseType: .mouseMoved,
                                          mouseCursorPosition: p, mouseButton: .left)
                else { throw Failure("无法创建鼠标事件。") }
                event.setIntegerValueField(.mouseEventWindowUnderMousePointer, value: Int64(win.windowID))
                event.postToPid(app.processIdentifier)
                return
            }
            let right = args[4] == "right"
            down = CGEvent(mouseEventSource: source, mouseType: right ? .rightMouseDown : .leftMouseDown,
                           mouseCursorPosition: p, mouseButton: right ? .right : .left)
            up = CGEvent(mouseEventSource: source, mouseType: right ? .rightMouseUp : .leftMouseUp,
                         mouseCursorPosition: p, mouseButton: right ? .right : .left)
            for event in [down, up] {
                event?.setIntegerValueField(.mouseEventWindowUnderMousePointer, value: Int64(win.windowID))
                event?.setIntegerValueField(.mouseEventWindowUnderMousePointerThatCanHandleThisEvent, value: Int64(win.windowID))
                event?.setIntegerValueField(.mouseEventClickState, value: 1)
            }
        } else if action == "wait" {
            Thread.sleep(forTimeInterval: Double(delay)/1000)
            return
        } else {
            throw Failure("游戏操作或坐标无效。")
        }
        guard let press = down, let release = up else { throw Failure("无法创建游戏输入事件。") }
        try foreground(app, win.windowID)
        let pid = app.processIdentifier
        // The parent gives this helper two seconds to finish a bounded press on shutdown.
        // Deferring termination through key-up prevents a cancelled session leaving a key down.
        let previous = signal(SIGTERM, SIG_IGN)
        defer { _ = signal(SIGTERM, previous) }
        press.flags = []
        release.flags = []
        press.postToPid(pid)
        defer { release.postToPid(pid) }
        Thread.sleep(forTimeInterval: Double(delay)/1000)
    }

    static func run() async throws {
        let args = Array(CommandLine.arguments.dropFirst())
        if args == ["check"] {
            try emit(["capture": CGPreflightScreenCaptureAccess(), "input": CGPreflightPostEventAccess()])
            return
        }
        guard args.count >= 3 else { throw Failure("缺少桌面适配参数。") }
        if args[0] == "launch" {
            try await launch(args[1], args[2])
            return
        }
        try requirePermissions()
        guard args.count >= 7, let pid = Int32(args[2]), let date = Double(args[3]),
              let window = UInt32(args[4]), let app = NSRunningApplication(processIdentifier: pid),
              samePath(app.bundleURL, args[1]), let actual = app.launchDate,
              abs(actual.timeIntervalSince1970 - date) < 0.0001 else {
            throw Failure("目标游戏进程已更换或退出。")
        }
        try foreground(app, window)
        let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true)
        guard let win = content.windows.first(where: {
            $0.windowID == window && $0.owningApplication?.processID == pid
        }) else { throw Failure("游戏窗口已关闭。") }
        guard geometry(win) == args[5] else {
            throw Failure("游戏窗口尺寸或位置发生变化，请以新的窗口启动会话。")
        }
        if args[0] == "capture" {
            try await capture(win, args[6])
        } else if args[0] == "act" {
            try act(app, win, Array(args.dropFirst(6)))
        } else {
            throw Failure("未知桌面命令。")
        }
    }

    static func main() async {
        do { try await run() }
        catch {
            let message = (error as? Failure)?.message ?? "macOS 游戏窗口操作失败，请检查授权和窗口状态。"
            FileHandle.standardError.write(Data((message + "\n").utf8))
            exit(1)
        }
    }
}
