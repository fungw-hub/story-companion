import AppKit
import WebKit
import PDFKit
import UniformTypeIdentifiers

final class Companion: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate {
    var window: NSWindow!
    var web: WKWebView!
    let resources = Bundle.main.resourceURL!
    var day = "latest"
    var ready = false
    var generation = 0
    var watchers: [String: DispatchSourceFileSystemObject] = [:]
    var pending: DispatchWorkItem?
    var lastVersion = ""
    var openedFiles: [String] = []
    let worker = DispatchQueue(label: "org.storycompanion.reader", qos: .userInitiated)

    func python(_ args: [String]) throws -> Data {
        let proc = Process(), output = Pipe()
        proc.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        proc.arguments = [resources.appendingPathComponent("companion.py").path] + args
        proc.standardOutput = output
        // The helper returns short errors; a single pipe also avoids a second blocked pipe.
        proc.standardError = output
        try proc.run()
        let data = output.fileHandleForReading.readDataToEndOfFile()
        proc.waitUntilExit()
        if proc.terminationStatus != 0 {
            throw NSError(domain: "Story Companion", code: Int(proc.terminationStatus),
                          userInfo: [NSLocalizedDescriptionKey: String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)])
        }
        return data
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let config = WKWebViewConfiguration()
        config.userContentController.add(self, name: "companion")
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1040, height: 760),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "Story Companion"
        window.minSize = NSSize(width: 510,height: 420)
        window.contentView = web
        window.center()
        let menu = NSMenu()
        let appItem = NSMenuItem(); menu.addItem(appItem)
        let appMenu = NSMenu(); appItem.submenu = appMenu
        appMenu.addItem(withTitle: "Quit Story Companion", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let edit = NSMenuItem(); menu.addItem(edit); let editMenu = NSMenu(title: "Edit"); edit.submenu = editMenu
        for (name, action, key) in [("Copy","copy:","c"),("Paste","paste:","v"),("Select All","selectAll:","a")] {
            editMenu.addItem(withTitle: name, action: NSSelectorFromString(action), keyEquivalent: key)
        }
        NSApp.mainMenu = menu
        let page = resources.appendingPathComponent("reader.html")
        web.loadFileURL(page, allowingReadAccessTo: page)
        window.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true)
    }
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let local = resources.appendingPathComponent("reader.html").standardizedFileURL
        decisionHandler(action.request.url?.standardizedFileURL == local ? .allow : .cancel)
    }
    func message(_ s: String) {
        web.callAsyncJavaScript("document.getElementById('status').textContent = msg", arguments: ["msg":s], in: nil, in: .page) { _ in }
    }
    func refresh(_ force: Bool) {
        guard ready else {return}
        generation += 1
        let token = generation, chosen = day, previous = lastVersion
        worker.async {
            do {
                let probe = try JSONSerialization.jsonObject(with: self.python(["watch","--day",chosen])) as! [String:Any]
                let version = probe["version"] as! String
                var payload: [String:Any]?
                if force || version != previous {
                    payload = try JSONSerialization.jsonObject(with: self.python(["live","--day",chosen])) as? [String:Any]
                }
                DispatchQueue.main.async {
                    guard token == self.generation else {return}
                    self.watch(probe["paths"] as? [String] ?? [])
                    if let data = payload {
                        self.web.callAsyncJavaScript("receive(packet)",arguments:["packet":data],in:nil,in:.page) { result in
                            if case .failure(let e) = result {self.message(e.localizedDescription)}
                        }
                        self.lastVersion = version
                    }
                }
            } catch {DispatchQueue.main.async {if token == self.generation {self.message(error.localizedDescription)}}}
        }
    }
    func watch(_ paths: [String]) {
        for path in Array(watchers.keys) where !paths.contains(path) {watchers.removeValue(forKey:path)?.cancel()}
        for path in paths where watchers[path] == nil {
            let fd = open(path, O_EVTONLY)
            if fd < 0 {continue}
            let source = DispatchSource.makeFileSystemObjectSource(fileDescriptor:fd,eventMask:[.write,.rename,.delete,.extend],queue:.main)
            source.setCancelHandler {close(fd)}
            source.setEventHandler { [weak self] in
                guard let self = self else {return}
                if let flags = self.watchers[path]?.data, !flags.intersection([.rename,.delete]).isEmpty {
                    self.watchers.removeValue(forKey:path)?.cancel()
                }
                self.pending?.cancel()
                let task = DispatchWorkItem { [weak self] in self?.refresh(false) }
                self.pending = task
                DispatchQueue.main.asyncAfter(deadline:.now()+0.5,execute:task)
            }
            watchers[path] = source; source.resume()
        }
    }
    func export(day: String?, cut: Int?, files: [String]) {
        let panel = NSSavePanel();panel.allowedContentTypes = [.html]
        panel.nameFieldStringValue = "Story Companion" + (cut.map {" through entry \($0)"} ?? "") + ".html"
        guard panel.runModal() == .OK, let url = panel.url else {return}
        var args = ["export","--output",url.path]
        if let d = day {args += ["--day",d]}
        if let n = cut {args += ["--through",String(n)]}
        args += ["--"] + files
        worker.async {
            do {_ = try self.python(args);DispatchQueue.main.async {NSWorkspace.shared.activateFileViewerSelecting([url]);self.message("Offline edition saved.")}}
            catch {DispatchQueue.main.async {let alert = NSAlert(error:error);alert.runModal()}}
        }
    }
    func application(_ sender: NSApplication, openFiles filenames: [String]) {
        if ready {export(day:nil,cut:nil,files:filenames)} else {openedFiles += filenames}
        sender.reply(toOpenOrPrint:.success)
    }
    func userContentController(_ controller: WKUserContentController, didReceive msg: WKScriptMessage) {
        guard msg.frameInfo.isMainFrame, let d = msg.body as? [String:Any],let action = d["action"] as? String else {return}
        switch action {
        case "ready": ready=true; refresh(true)
            if !openedFiles.isEmpty {let files=openedFiles;openedFiles=[];DispatchQueue.main.async {self.export(day:nil,cut:nil,files:files)}}
        case "refresh": refresh(true)
        case "select": if let value=d["day"] as? String {day=value;refresh(true)}
        case "export": if let d=d["day"] as? String,let cut=(msg.body as? [String:Any])?["cut"] as? Int {export(day:d,cut:cut,files:[])}
        default: break
        }
    }
    func applicationDidBecomeActive(_ notification: Notification) {refresh(false)}
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {true}
}

let app = NSApplication.shared
let delegate = Companion()
app.setActivationPolicy(.regular);app.delegate=delegate;app.run()
