import Foundation

struct Settings: Decodable {
    let url: String
    let endpoint: String
    let name: String
    var isHost: Bool { endpoint == "http://127.0.0.1:47361" }
    #if UNIPASTE_TEST
    static let base = URL(fileURLWithPath: CommandLine.arguments[1])
    #else
    static let base = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/UniPaste")
    #endif
    static func load() throws -> Settings {
        let value = try JSONDecoder().decode(Self.self, from: Data(contentsOf: base.appendingPathComponent("settings.json")))
        guard let url = URL(string:value.url), url.scheme == "https", url.host?.hasSuffix(".ts.net") == true,
              url.port == 47362, url.user == nil, url.password == nil, url.path.isEmpty,
              url.query == nil, url.fragment == nil, value.endpoint == value.url || value.isHost
        else { throw URLError(.badURL) }
        return value
    }
}

private final class NoRedirect: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) { completionHandler(nil) }
}

struct Reply {
    var code: Int
    var rev: String
    var body: Data
    var mime: String
}

final class Link {
    private let endpoint: String
    private let auth: String
    private let session: URLSession
    private let isolated: Bool
    init(_ settings: Settings, isolated: Bool = false) throws {
        endpoint = settings.endpoint
        self.isolated = isolated
        #if UNIPASTE_TEST
        auth = ProcessInfo.processInfo.environment[settings.name]!
        #else
        let key = Settings.base.appendingPathComponent("device.key")
        let attrs = try FileManager.default.attributesOfItem(atPath: key.path)
        guard attrs[.type] as? FileAttributeType == .typeRegular, (attrs[.posixPermissions] as? NSNumber)?.intValue == 0o600
        else { throw URLError(.noPermissionsToReadFile) }
        auth = try String(contentsOf: key, encoding: .utf8)
        guard auth.utf8.count == 43, auth.range(of: #"^[a-zA-Z0-9_-]{43}$"#, options: .regularExpression) != nil
        else { throw URLError(.cannotDecodeContentData) }
        #endif
        let config = URLSessionConfiguration.ephemeral
        config.urlCache = nil
        config.httpCookieStorage = nil
        config.urlCredentialStorage = nil
        config.connectionProxyDictionary = ["HTTPEnable": 0, "HTTPSEnable": 0, "SOCKSEnable": 0, "ProxyAutoConfigEnable": 0]
        config.timeoutIntervalForRequest = 27
        config.timeoutIntervalForResource = 40
        session = URLSession(configuration: config, delegate: NoRedirect(), delegateQueue: nil)
    }
    @discardableResult
    func send(_ path: String, method: String = "GET", clip: Clip? = nil, expected: String? = nil,
              done: @escaping (Reply) -> Void) -> URLSessionDataTask {
        var req = URLRequest(url: URL(string: endpoint + "/v1/" + path)!)
        req.httpMethod = method
        req.setValue("Bearer " + auth, forHTTPHeaderField: "Authorization")
        if isolated { req.setValue("isolated", forHTTPHeaderField: "X-UniPaste-Test") }
        if let expected { req.setValue(expected, forHTTPHeaderField: "If-Match") }
        if let clip {
            req.setValue(clip.mime, forHTTPHeaderField: "Content-Type")
            req.httpBody = clip.data
        }
        let task = session.dataTask(with: req) { data, response, error in
            let http = response as? HTTPURLResponse
            let result = Reply(code: (error as NSError?)?.code ?? http?.statusCode ?? 0,
                rev: http?.value(forHTTPHeaderField: "X-Revision") ?? "",
                body: data ?? Data(), mime: http?.mimeType ?? "")
            DispatchQueue.main.async { done(result) }
        }
        task.resume()
        return task
    }
}
