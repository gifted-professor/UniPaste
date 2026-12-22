import AppKit
import CoreImage

final class UniPaste: NSObject, NSApplicationDelegate, NSMenuDelegate {
    let settings: Settings
    let link: Link
    private var item: NSStatusItem!
    private let menu = NSMenu()
    let board: NSPasteboard
    private var version = 0
    private var revision = ""
    private var epoch = 0
    private var request: URLSessionTask?
    private var pollID = 0
    private var upload: URLSessionTask?
    private var pending: Clip?
    var paused: Bool
    private(set) var online = false
    private var attempts = 0
    private var caption = "正在连接…"
    private var detail = "等待新复制的内容"
    private var lastStatus = ""
    private var timer: Timer?
    private var lastTick = Date()
    private var promptSeen = false

    init(settings: Settings, link: Link, board: NSPasteboard = .general,
         paused: Bool = UserDefaults.standard.bool(forKey: "paused")) {
        self.board = board
        self.paused = paused
        self.settings = settings
        self.link = link
        super.init()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        item.menu = menu
        menu.delegate = self
        NSWorkspace.shared.notificationCenter.addObserver(self, selector: #selector(wake),
            name: NSWorkspace.didWakeNotification, object: nil)
        reset()
        let t = Timer(timeInterval: 0.32, repeats: true) { [weak self] _ in self?.tick() }
        t.tolerance = 0.06
        RunLoop.main.add(t, forMode: .common)
        timer = t
    }

    private func update(_ message: String, connected: Bool) {
        online = connected
        caption = message
        let symbol = paused ? "pause.circle" : (online ? "doc.on.clipboard" : "exclamationmark.icloud")
        let icon = NSImage(systemSymbolName: symbol, accessibilityDescription: "UniPaste")
        icon?.isTemplate = true
        item?.button?.image = icon
        item?.button?.toolTip = "UniPaste · " + caption
        let reading: String
        if #available(macOS 15.4, *) {
            switch board.accessBehavior {
            case .alwaysAllow: reading = "allowed"
            case .alwaysDeny: reading = "denied"
            case .ask: reading = "ask"
            default: reading = "default"
            }
        } else { reading = "system" }
        let state = paused ? "paused" : (connected ? "connected" : "connecting")
        if lastStatus != state + reading {
            lastStatus = state + reading
            let data = try? JSONSerialization.data(withJSONObject: ["connection": state, "pastePermission": reading])
            try? data?.write(to: Settings.base.appendingPathComponent("status.json"), options: .atomic)
        }
    }

    @objc private func wake() { reset() }

    func reset() {
        epoch += 1
        request?.cancel()
        upload?.cancel()
        upload = nil
        pending = nil
        revision = ""
        // Ignore old content on startup, after a pause, or after waking up.
        version = board.changeCount
        lastTick = Date()
        update(paused ? "已暂停" : "正在连接…", connected: false)
        if !paused { poll() }
    }

    private func retry(_ code: Int) {
        attempts = min(attempts + 1, 5)
        epoch += 1
        upload?.cancel()
        request?.cancel()
        pending = nil
        upload = nil
        let current = epoch
        update(code == 401 ? "设备授权已失效" : "连接中断，正在重试", connected: false)
        DispatchQueue.main.asyncAfter(deadline: .now() + Double(1 << (attempts-1))) { [weak self] in
            guard let self, self.epoch == current else { return }
            self.reset()
        }
    }

    private func poll() {
        pollID += 1
        let id = pollID
        let current = epoch
        let path = revision.isEmpty ? "head" : "events?since=" + revision
        request = link.send(path) { [weak self] reply in
            guard let self, self.epoch == current, self.pollID == id, !self.paused else { return }
            guard [200,204].contains(reply.code), reply.rev.utf8.count == 32, reply.rev.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }) else {
                self.retry(reply.code)
                return
            }
            self.attempts = 0
            if !self.online {
                self.version = self.board.changeCount
                self.update("自动同步已连接", connected: true)
            }
            self.revision = reply.rev
            if reply.code == 200 && self.upload == nil && self.pending == nil &&
                self.board.changeCount == self.version && Date().timeIntervalSince(self.lastTick) < 4 {
                let value = Clip(mime: reply.mime, data: reply.body)
                if ClipboardIO.apply(value, to: self.board) {
                    self.version = self.board.changeCount
                    self.detail = reply.mime == "image/png" ? "已接收图片" : "已接收文字"
                } else { self.detail = "已跳过不支持或敏感的内容" }
            }
            self.poll()
        }
    }

    func tick() {
        let now = Date()
        let gap = now.timeIntervalSince(lastTick)
        lastTick = now
        if gap > 40 && !paused { reset(); return }
        guard !paused, online, board.changeCount != version else { return }
        version = board.changeCount
        pending = nil
        if #available(macOS 15.4, *) {
            if board.accessBehavior == .alwaysDeny || (board.accessBehavior == .ask && promptSeen) {
                detail = "请在系统设置中允许粘贴"
                update(caption, connected: true)
                return
            }
            promptSeen = board.accessBehavior != .alwaysAllow
        }
        let value = ClipboardIO.capture(board)
        update(caption, connected: true)
        guard let value, board.changeCount == version else {
            detail = "已跳过受保护或不支持的内容"
            return
        }
        pending = value
        sendNext()
    }

    private func sendNext() {
        guard upload == nil, let clip = pending else { return }
        pending = nil
        let current = epoch
        // Do not apply a delayed long-poll response over a newer local copy.
        // Resume at the acknowledged revision, including the winner of a conflict.
        pollID += 1
        request?.cancel()
        request = nil
        upload = link.send("clip", method: "POST", clip: clip, expected: revision) { [weak self] reply in
            guard let self, current == self.epoch else { return }
            self.upload = nil
            switch reply.code {
            case 204: self.detail = clip.mime == "image/png" ? "已发送图片" : "已发送文字"
            case 409: self.detail = "同时发生复制，已保留本机内容"
            case 413, 422: self.detail = "已跳过过大或敏感的内容"
            default: self.retry(reply.code); return
            }
            if [204,409].contains(reply.code) {
                guard reply.rev.range(of: #"^[a-f0-9]{32}$"#, options: .regularExpression) != nil else {
                    self.retry(0)
                    return
                }
                self.revision = reply.rev
            }
            self.sendNext()
            if self.upload == nil { self.poll() }
        }
    }

    private func row(_ text: String, _ command: Selector? = nil, _ key: String = "") {
        let entry = NSMenuItem(title: text, action: command, keyEquivalent: key)
        entry.target = self
        entry.isEnabled = command != nil
        menu.addItem(entry)
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        row("UniPaste   ·   " + settings.name)
        row(caption)
        if !paused && online { row(detail) }
        menu.addItem(.separator())
        row(paused ? "恢复自动同步" : "暂停自动同步", #selector(toggle))
        if settings.isHost {
            row("配对新设备…", #selector(invite))
            row("断开所有其他设备…", #selector(revoke))
        } else {
            row("在中转 Mac 上管理配对")
        }
        if #available(macOS 15.4, *), board.accessBehavior != .alwaysAllow {
            menu.addItem(.separator())
            row("设置粘贴权限…", #selector(privacy))
        }
        menu.addItem(.separator())
        row("重新连接", #selector(reconnect))
        row("退出 UniPaste", #selector(quit), "q")
    }

    @objc private func toggle() {
        paused.toggle()
        UserDefaults.standard.set(paused, forKey: "paused")
        promptSeen = false
        detail = "等待新复制的内容"
        reset()
    }
    @objc private func reconnect() { promptSeen = false; reset() }
    @objc private func quit() { NSApp.terminate(nil) }

    private func notice(_ title: String, _ description: String) {
        let a = NSAlert()
        a.messageText = title
        a.informativeText = description
        a.addButton(withTitle: "知道了")
        NSApp.activate(ignoringOtherApps: true)
        a.runModal()
    }

    @objc private func privacy() {
        notice("允许 UniPaste 读取新复制的内容", "在系统设置里搜索「粘贴」或「Paste」，将 UniPaste 的“从其他 App 粘贴”设为允许。若还没有列出 UniPaste，请先复制一段普通文字，触发系统提示。")
        NSWorkspace.shared.open(URL(fileURLWithPath: "/System/Applications/System Settings.app"))
    }

    @objc private func revoke() {
        let a = NSAlert()
        a.messageText = "断开所有其他设备？"
        a.informativeText = "其他 Mac、手机和平板都需要重新配对。当前配对码将失效，中转内容也会清空。"
        a.addButton(withTitle: "取消")
        a.addButton(withTitle: "断开其他设备")
        NSApp.activate(ignoringOtherApps: true)
        if a.runModal() == .alertSecondButtonReturn {
            link.send("peers", method: "DELETE") { [weak self] reply in
                self?.notice(reply.code == 204 ? "其他设备已断开" : "断开失败", reply.code == 204 ? "可随时重新配对。" : "请检查 Tailscale 连接。")
            }
        }
    }

    @objc private func invite() {
        link.send("invite", method: "POST") { [weak self] reply in
            guard let self else { return }
            guard reply.code == 200, let info = try? JSONDecoder().decode([String:String].self, from: reply.body),
                  let code = info["code"], code.count == 8 else {
                self.notice("暂时无法配对", "请确认 Tailscale 已连接且中转 Mac 在线。")
                return
            }
            let a = NSAlert()
            a.messageText = "配对新设备"
            a.informativeText = "在同一个 Tailscale 网络中，手机和平板扫码打开网页，另一台 Mac 在安装时填写下方网址。配对码仅限一台设备，2 分钟有效。"
            let stack = NSStackView()
            stack.orientation = .vertical
            stack.alignment = .centerX
            stack.spacing = 10
            if let f = CIFilter(name: "CIQRCodeGenerator") {
                f.setValue(Data(self.settings.url.utf8), forKey: "inputMessage")
                f.setValue("M", forKey: "inputCorrectionLevel")
                if let ci = f.outputImage?.transformed(by: .init(scaleX: 10, y: 10)),
                   let cg = CIContext().createCGImage(ci, from: ci.extent) {
                    let box = NSView(frame: NSRect(x: 0, y: 0, width: 218, height: 218))
                    box.wantsLayer = true
                    box.layer?.backgroundColor = NSColor.white.cgColor
                    let v = NSImageView(frame: NSRect(x: 16, y: 16, width: 186, height: 186))
                    v.image = NSImage(cgImage: cg, size: v.frame.size)
                    box.addSubview(v)
                    box.widthAnchor.constraint(equalToConstant: 218).isActive = true
                    box.heightAnchor.constraint(equalToConstant: 218).isActive = true
                    stack.addArrangedSubview(box)
                }
            }
            let pin = NSTextField(labelWithString: String(code.prefix(4)) + " " + String(code.suffix(4)))
            pin.font = .monospacedDigitSystemFont(ofSize: 26, weight: .semibold)
            stack.addArrangedSubview(pin)
            let url = NSTextField(wrappingLabelWithString: self.settings.url)
            url.font = .systemFont(ofSize: 11)
            url.alignment = .center
            url.isSelectable = true
            url.preferredMaxLayoutWidth = 298
            stack.addArrangedSubview(url)
            stack.frame = NSRect(x: 0, y: 0, width: 310, height: 306)
            a.accessoryView = stack
            a.addButton(withTitle: "完成")
            NSApp.activate(ignoringOtherApps: true)
            let timer = Timer(timeInterval: 120, repeats: false) { [weak a] _ in
                if let a, NSApp.modalWindow === a.window { NSApp.abortModal() }
            }
            RunLoop.main.add(timer, forMode: .modalPanel)
            a.runModal()
            timer.invalidate()
        }
    }
}
