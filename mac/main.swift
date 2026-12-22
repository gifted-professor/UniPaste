import AppKit

do {
    let settings = try Settings.load()
    let isolated = CommandLine.arguments.count >= 3 && CommandLine.arguments[1] == "--verify"
    let link = try Link(settings, isolated: isolated)
    if isolated {
        Verify.run(link, CommandLine.arguments)
    } else {
        let app = NSApplication.shared
        let delegate = UniPaste(settings: settings, link: link)
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }
} catch {
    print("UniPaste configuration unavailable.")
    exit(1)
}
