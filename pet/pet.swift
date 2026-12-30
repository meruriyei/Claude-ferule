// The window she lives in: transparent, on the desktop or on the corner of the Claude window. Everything drawn is web/pet.html.
import AppKit
import WebKit

let CLAUDE = "com.anthropic.claudefordesktop"
let SIZES: [(String, CGFloat)] = [("small", 150), ("medium", 210), ("large", 300)]     // her width with the whip; the window is wider for the bubble
let base = CommandLine.arguments[1], icon = CommandLine.arguments[2], offSwitch = CommandLine.arguments[3], query = CommandLine.arguments.count > 4 ? CommandLine.arguments[4] : ""
let saved = UserDefaults(suiteName: "ferule-pet")!

/// Takes the mouse for the page: a click is a lash, a drag moves the window.
final class Hands: NSView {
    weak var pet: Pet?
    var start = NSPoint.zero, origin = NSPoint.zero, moved = false
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseDown(with e: NSEvent) { start = NSEvent.mouseLocation; origin = window!.frame.origin; moved = false }
    override func mouseDragged(with e: NSEvent) {
        let p = NSEvent.mouseLocation
        if !moved && hypot(p.x - start.x, p.y - start.y) < 5 { return }
        moved = true
        pet?.isDragged = true
        window!.setFrameOrigin(NSPoint(x: origin.x + p.x - start.x, y: origin.y + p.y - start.y))
    }
    override func mouseUp(with e: NSEvent) {
        if moved { pet?.dropped(); return }
        pet?.call("pet.hit(\(e.locationInWindow.x),\(bounds.height - e.locationInWindow.y))") { [weak self] v in if v as? Bool == true { self?.pet?.wall.toggle() } }
    }
    override func rightMouseDown(with e: NSEvent) { pet?.showMenu(at: e) }
}

/// The wall: slips of paper beside her, and nothing else. A click puts it away.
final class Wall: NSObject, WKScriptMessageHandler {
    final class Paper: WKWebView {
        var clicked: () -> Void = {}
        override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
        override func mouseUp(with e: NSEvent) { clicked() }
        override func rightMouseDown(with e: NSEvent) {}
    }
    unowned let pet: Pet
    var panel: NSPanel!, web: Paper!, isOpen = false, isReady = false
    var width: CGFloat { pet.panel.frame.width < 205 ? 170 : pet.panel.frame.width < 250 ? 190 : 236 }
    init(_ p: Pet) { pet = p }

    func toggle() { isOpen ? shut() : open() }
    /// Shown clear at first: a page in a window that is not on screen does not run.
    func open() {
        isOpen = true
        if panel == nil {
            let conf = WKWebViewConfiguration()
            conf.userContentController.add(self, name: "wall")
            panel = Pet.clearPanel(NSRect(x: 0, y: 0, width: width, height: 100))
            web = Paper(frame: NSRect(x: 0, y: 0, width: width, height: 100), configuration: conf)
            web.setValue(false, forKey: "drawsBackground")
            web.autoresizingMask = [.width, .height]
            web.clicked = { [weak self] in self?.shut() }
            panel.contentView = web
            place(100)
            web.load(URLRequest(url: URL(string: base + "wall.html" + query)!))
        } else { place(panel.frame.height); if isReady { fill() } }
    }
    func fill() {
        let id = Pet.clean(pet.state["now"] as? String)
        web.evaluateJavaScript("wall.open('\(id)')")
    }
    func shut() {
        isOpen = false
        web?.evaluateJavaScript("wall.shut()")
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.18) { [self] in
            if !isOpen, let p = panel { pet.panel.removeChildWindow(p); p.orderOut(nil) }
        }
    }
    func userContentController(_ c: WKUserContentController, didReceive m: WKScriptMessage) {
        guard let d = m.body as? [String: Any] else { return }
        if d["ready"] != nil { isReady = true; if isOpen { fill() } }
        if let h = d["height"] as? Double, isOpen { place(CGFloat(h)); panel.alphaValue = 1 }
    }
    /// Beside her on the roomier side, standing on the same line, as high as the slips need and the screen allows.
    func place(_ height: CGFloat) {
        let f = pet.panel.frame, area = (pet.panel.screen ?? NSScreen.main!).visibleFrame
        let h = min(height, 400, area.height - 20), inset = (f.width - 64) * 0.1
        let left = f.minX - width + inset, right = f.maxX - inset
        let x = left >= area.minX ? left : min(right, area.maxX - width)
        let y = max(area.minY, min(f.minY, area.maxY - h))
        panel.setFrame(NSRect(x: x, y: y, width: width, height: h), display: true)
        if panel.parent == nil { panel.alphaValue = 0; pet.panel.addChildWindow(panel, ordered: .above) }
    }
}

final class Pet: NSObject, NSApplicationDelegate, NSMenuDelegate {
    var panel: NSPanel!, web: WKWebView!, hands: Hands!, item: NSStatusItem!
    lazy var wall = Wall(self)
    var isDragged = false, isInside = false, hasSeenClaude = false, tick = 0, state: [String: Any] = [:]
    /// Distance of her lower right corner from that of the Claude window; nil on the desktop.
    var hold: NSPoint? = saved.object(forKey: "x") == nil ? NSPoint(x: 14, y: 14)
        : saved.bool(forKey: "free") ? nil : NSPoint(x: saved.double(forKey: "x"), y: saved.double(forKey: "y"))

    func applicationDidFinishLaunching(_ n: Notification) {
        let width = SIZES.first { $0.0 == saved.string(forKey: "size") }?.1 ?? 210
        let screen = NSScreen.main!.visibleFrame
        var at = NSPoint(x: screen.maxX - Pet.size(width).width - 24, y: screen.minY + 24)
        if hold == nil { at = NSPoint(x: saved.double(forKey: "x"), y: saved.double(forKey: "y")) }
        var frame = NSRect(origin: at, size: Pet.size(width))
        let area = NSScreen.screens.first { $0.visibleFrame.intersects(frame) }?.visibleFrame ?? screen, side = (frame.width - width * 0.7) / 2     // clear on both sides
        frame.origin.x = max(area.minX - side, min(frame.minX, area.maxX - frame.width + side))
        frame.origin.y = max(area.minY, min(frame.minY, area.maxY - frame.height))
        panel = Pet.clearPanel(frame)
        panel.ignoresMouseEvents = true; panel.level = .floating
        let conf = WKWebViewConfiguration()
        conf.mediaTypesRequiringUserActionForPlayback = []
        let bounds = NSRect(origin: .zero, size: frame.size), box = NSView(frame: bounds)
        web = WKWebView(frame: bounds, configuration: conf)
        web.setValue(false, forKey: "drawsBackground")
        hands = Hands(frame: bounds); hands.pet = self
        for v in [web!, hands!] as [NSView] { v.autoresizingMask = [.width, .height]; box.addSubview(v) }
        panel.contentView = box
        web.load(URLRequest(url: URL(string: base + "pet.html" + query)!))
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        if let i = NSImage(contentsOfFile: icon) { i.size = NSSize(width: 20, height: 20); item.button?.image = i }
        let menu = NSMenu(); menu.delegate = self; item.menu = menu
        panel.orderFrontRegardless()
        RunLoop.main.add(Timer(timeInterval: 1 / 30, repeats: true) { [weak self] _ in self?.beat() }, forMode: .common)
    }

    static func clearPanel(_ frame: NSRect) -> NSPanel {
        let p = NSPanel(contentRect: frame, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        p.isOpaque = false; p.backgroundColor = .clear; p.hasShadow = false; p.hidesOnDeactivate = false
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        return p
    }
    static func clean(_ id: String?) -> String { (id ?? "").filter { $0.isLetter || $0.isNumber || "._-".contains($0) } }
    static func size(_ w: CGFloat) -> NSSize { NSSize(width: max(w, 200), height: (w * 0.7).rounded() + 42) }
    func call(_ js: String, _ done: ((Any?) -> Void)? = nil) { web.evaluateJavaScript(js) { v, _ in done?(v) } }

    func beat() {
        tick += 1
        if tick % 30 == 1 { call("pet.menu()") { [weak self] v in self?.state = v as? [String: Any] ?? self?.state ?? [:] } }
        if !isDragged && hold != nil && tick % 3 == 0 { follow() }
        guard panel.isVisible, !isDragged else { return }
        let m = NSEvent.mouseLocation
        if panel.frame.contains(m) {
            isInside = true
            call("pet.at(\(m.x - panel.frame.minX),\(panel.frame.maxY - m.y))") { [weak self] v in self?.panel.ignoresMouseEvents = !((v as? Bool) ?? false) }
        } else if isInside {
            isInside = false; panel.ignoresMouseEvents = true
            call("pet.at(-1,-1)")
        }
    }

    /// The front window of the Claude app: number, frame in screen coordinates, and whether she is right above it already.
    func claude() -> (Int, NSRect, Bool)? {
        let pids = Set(NSRunningApplication.runningApplications(withBundleIdentifier: CLAUDE).filter { !$0.isHidden }.map { $0.processIdentifier })
        guard !pids.isEmpty, let all = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] else { return nil }
        var above = 0
        for w in all where (w[kCGWindowLayer as String] as? Int) == 0 {
            let number = w[kCGWindowNumber as String] as? Int ?? 0
            if pids.contains(w[kCGWindowOwnerPID as String] as? Int32 ?? 0), let b = w[kCGWindowBounds as String] as? [String: CGFloat],
               let x = b["X"], let y = b["Y"], let width = b["Width"], let height = b["Height"], width >= 360, height >= 300 {
                let top = NSScreen.screens[0].frame.maxY
                return (number, NSRect(x: x, y: top - y - height, width: width, height: height), above == panel.windowNumber)
            }
            above = number
        }
        return nil
    }

    func follow() {
        guard let h = hold else { return }
        guard let (number, frame, isAbove) = claude() else {
            if !NSRunningApplication.runningApplications(withBundleIdentifier: CLAUDE).isEmpty { if panel.isVisible { panel.orderOut(nil) } }
            else if !hasSeenClaude && !panel.isVisible { panel.level = .floating; panel.orderFrontRegardless() }     // used from a terminal: she stays on the desktop
            return
        }
        hasSeenClaude = true
        let p = NSPoint(x: frame.maxX - h.x - panel.frame.width, y: frame.minY + h.y)
        if panel.frame.origin != p { panel.setFrameOrigin(p) }
        if panel.level != .normal { panel.level = .normal }
        if !panel.isVisible || !isAbove { panel.order(.above, relativeTo: number) }
    }

    /// Dropped with her middle over the Claude window she stays on it; anywhere else she stays on the desktop.
    func dropped() {
        isDragged = false
        let f = panel.frame
        if let (_, c, _) = claude(), c.contains(NSPoint(x: f.midX, y: f.midY)) { hold = NSPoint(x: c.maxX - f.maxX, y: f.minY - c.minY) } else { hold = nil }
        if hold == nil { panel.level = .floating; panel.orderFrontRegardless() }
        remember()
    }
    func remember() {
        let p = hold ?? panel.frame.origin
        saved.set(p.x, forKey: "x"); saved.set(p.y, forKey: "y"); saved.set(hold == nil, forKey: "free")
    }

    func showMenu(at e: NSEvent) {
        let menu = NSMenu()
        menuNeedsUpdate(menu)
        NSMenu.popUpContextMenu(menu, with: e, for: hands)
    }
    func menuNeedsUpdate(_ menu: NSMenu) {
        let d = state, t = d["text"] as? [String: String] ?? ["quit": "Quit"]
        func label(_ k: String) -> String { t[k] ?? k }
        menu.removeAllItems()
        func add(_ m: NSMenu, _ title: String, _ action: Selector?, _ value: Any? = nil, on: Bool = false) {
            let i = NSMenuItem(title: title, action: action, keyEquivalent: ""); i.target = self; i.representedObject = value; i.state = on ? .on : .off; m.addItem(i)
        }
        let sessions = d["sessions"] as? [[String: Any]] ?? [], picked = d["picked"] as? String
        if sessions.isEmpty { add(menu, label("none"), nil) } else {
            let names = NSMenu()
            add(names, label("auto"), #selector(pick(_:)), "", on: picked == nil)
            names.addItem(.separator())
            for s in sessions { add(names, (s["title"] as? String ?? "") + ((s["busy"] as? Bool ?? false) ? " ⌨︎" : ""), #selector(pick(_:)), s["id"], on: picked == s["id"] as? String) }
            let who = NSMenuItem(title: label("who"), action: nil, keyEquivalent: ""); who.submenu = names; menu.addItem(who)
        }
        menu.addItem(.separator())
        let sizes = NSMenu()
        for (name, w) in SIZES { add(sizes, label(name), #selector(resize(_:)), name, on: panel.frame.size == Pet.size(w)) }
        let size = NSMenuItem(title: label("size"), action: nil, keyEquivalent: ""); size.submenu = sizes; menu.addItem(size)
        add(menu, label("ferule"), #selector(toggleFerule), on: !FileManager.default.fileExists(atPath: offSwitch))
        add(menu, label("sound"), #selector(sound), on: !(d["quiet"] as? Bool ?? false))
        let tongues = NSMenu()
        for (id, title) in [("zh", "中文"), ("en", "English")] { add(tongues, title, #selector(speak(_:)), id, on: d["lang"] as? String == id) }
        let tongue = NSMenuItem(title: label("lang"), action: nil, keyEquivalent: ""); tongue.submenu = tongues; menu.addItem(tongue)
        add(menu, label("wall"), #selector(toggleWall), on: wall.isOpen)
        menu.addItem(.separator())
        add(menu, label("quit"), #selector(quit))
    }

    @objc func pick(_ i: NSMenuItem) {
        call("pet.pick('\(Pet.clean(i.representedObject as? String))')")
        if wall.isOpen { wall.shut() }
    }
    @objc func resize(_ i: NSMenuItem) {
        guard let name = i.representedObject as? String, let w = SIZES.first(where: { $0.0 == name })?.1 else { return }
        saved.set(name, forKey: "size")
        if wall.isOpen { wall.shut() }
        let f = panel.frame, s = Pet.size(w)
        panel.setFrame(NSRect(x: f.maxX - s.width, y: f.minY, width: s.width, height: s.height), display: true)
        remember()
    }
    /// While this file is there the hooks say nothing and a lash is only a lash. Not on the network: Claude must not find the switch.
    @objc func toggleFerule() {
        let files = FileManager.default
        if files.fileExists(atPath: offSwitch) { try? files.removeItem(atPath: offSwitch) } else { files.createFile(atPath: offSwitch, contents: nil) }
    }
    @objc func speak(_ i: NSMenuItem) {
        guard let id = i.representedObject as? String, ["zh", "en"].contains(id) else { return }
        call("pet.speak('\(id)')") { [self] _ in
            call("pet.menu()") { [self] v in state = v as? [String: Any] ?? state }
            if wall.isOpen { wall.fill() }
        }
    }
    @objc func sound() { call("pet.quiet()") }
    @objc func toggleWall() { wall.toggle() }
    @objc func quit() { exit(10) }      // 10: she was sent away; anything else and she comes back with the next session
}

let app = NSApplication.shared, pet = Pet()
app.delegate = pet
app.setActivationPolicy(.accessory)
app.run()
