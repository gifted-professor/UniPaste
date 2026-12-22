import AppKit

@main
struct MonitorTest {
    static func main() throws {

        func connect(_ name: String) throws -> UniPaste {
            let s = Settings(url:"",endpoint: CommandLine.arguments[2],name:name)
            let client = UniPaste(settings:s,link:try Link(s),board: .withUniqueName(),paused:false)
            client.reset()
            return client
        }
        let a = try connect("TEST_A")
        let b = try connect("TEST_B")
        defer { a.board.releaseGlobally(); b.board.releaseGlobally() }
        func wait(_ yes: () -> Bool, _ limit: Double = 3) -> Bool {
            let end = Date().addingTimeInterval(limit)
            while Date() < end {
                a.tick(); b.tick()
                if yes() { return true }
                RunLoop.main.run(until:Date().addingTimeInterval(0.02))
            }
            return yes()
        }
        func copy(_ board: NSPasteboard, _ string: String) {
            board.prepareForNewContents(with:.currentHostOnly)
            precondition(board.setString(string,forType:.string))
        }
        guard wait({ a.online && b.online }) else { fatalError("startup") }
        copy(a.board, "自动同步 · 测试一")
        precondition(wait { b.board.string(forType:.string) == "自动同步 · 测试一" })
        copy(b.board, "反向测试 🐈")
        precondition(wait { a.board.string(forType:.string) == "反向测试 🐈" })
        let first = a.board.changeCount
        copy(b.board, "验证码样例")
        precondition(!wait({a.board.changeCount != first}, 0.5))
        b.paused = true
        b.reset()
        copy(a.board, "暂停期间")
        _ = wait({false}, 0.5)
        b.paused = false
        b.reset()
        precondition(wait { b.online })
        precondition(b.board.string(forType:.string) == "验证码样例")
        copy(a.board, "恢复同步")
        precondition(wait { b.board.string(forType:.string) == "恢复同步" })
        let png = try Data(contentsOf:URL(fileURLWithPath: CommandLine.arguments[3]))
        b.board.prepareForNewContents(with:.currentHostOnly)
        precondition(b.board.setData(png,forType:.png))
        precondition(wait { a.board.types?.contains(.png) == true })
        let version = b.board.changeCount
        precondition(!wait({b.board.changeCount != version}, 0.5))
        // Each delivery must precede the next copy. Bursts intentionally coalesce.
        for i in 0..<100 {
            let (source, dest) = i % 2 == 0 ? (a,b) : (b,a)
            let message = "round trip sample #" + String(i)
            copy(source.board, message)
            guard wait({ dest.board.string(forType:.string) == message }) else {
                fatalError("missed delivery at round " + String(i))
            }
        }
        copy(a.board,"simultaneous left")
        copy(b.board,"simultaneous right")
        a.tick()
        b.tick()
        _ = wait({false},0.25)
        precondition(a.board.string(forType:.string) == "simultaneous left")
        precondition(b.board.string(forType:.string) == "simultaneous right")
        copy(b.board, "fresh after conflict")
        precondition(wait { a.board.string(forType:.string) == "fresh after conflict" })
        for i in 0..<60 {
            copy(a.board, "burst item " + String(i))
            a.tick()
        }
        precondition(wait { b.board.string(forType:.string) == "burst item 59" })
        try Data().write(to:Settings.base.appendingPathComponent("disconnect"))
        precondition(wait({!a.online && !b.online}, 5))
        copy(a.board, "offline sample")
        precondition(wait({a.online && b.online}, 9))
        _ = wait({false}, 0.3)
        precondition(b.board.string(forType:.string) == "burst item 59")
        copy(b.board, "new after reconnect")
        precondition(wait { a.board.string(forType:.string) == "new after reconnect" })
        print("PASS private boards, PNG, no echo, filter, pause, 100 deliveries, simultaneous edits, burst, disconnect and restart")
    }
}
