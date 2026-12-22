import AppKit

// Uses a private named board and a separate in-memory test channel on the hub.
// Never touch the general pasteboard, even when a test fails.
enum Verify {
    static func check(_ ok: Bool, _ stage: String) {
        if !ok { print("FAIL: " + stage); exit(2) }
    }
    static func run(_ link: Link, _ args: [String]) {
        let board = NSPasteboard.withUniqueName()
        let image = args.contains("image")
        let from = args.contains("laptop") ? "laptop" : "desktop"
        let fixture = image ? Data(base64Encoded: "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNQLtkDAAIRAVRltm2vAAAAAElFTkSuQmCC")! : Data("UniPaste 独立测试 🍵 — \(from)\n第二行".utf8)
        let kind: NSPasteboard.PasteboardType = image ? .png : .string
        let action = args[2]
        let finish = { (message: String) -> Void in board.releaseGlobally(); print(message); exit(0) }
        if action == "send" {
            board.setData(fixture, forType: kind)
            guard let clip = ClipboardIO.capture(board) else { check(false, "capture"); return }
            link.send("clip", method: "POST", clip: clip) { reply in
                check(reply.code == 204 && !reply.rev.isEmpty, "upload \(reply.code)")
                finish("PASS private board -> isolated relay, \(clip.mime)")
            }
        } else if action == "read" {
            link.send("events?since=fixture") { reply in
                check(reply.code == 200, "download \(reply.code)")
                check(ClipboardIO.apply(Clip(mime: reply.mime, data: reply.body), to: board), "apply")
                check(board.data(forType: kind) == fixture && ClipboardIO.capture(board) == nil, "verify")
                finish("PASS isolated relay -> private board, exact match, echo blocked")
            }
        } else {
            link.send("head") { reply in
                check(reply.code == 204 && !reply.rev.isEmpty, "connect \(reply.code)")
                finish("PASS authenticated")
            }
        }
        RunLoop.main.run(until: Date().addingTimeInterval(45))
        check(false, "timeout")
    }
}
