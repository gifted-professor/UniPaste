"""Repeat a write + long-poll read + echo check on an isolated local relay."""
import sys
from time import monotonic
import test_hub

def main(rounds):
    case = test_hub.HubTests()
    case.setUp()
    case.start_hub()
    try:
        rev = case.request("GET", "/v1/head", case.admin)[1]
        start = monotonic()
        for n in range(rounds):
            sender, receiver = (case.admin, case.mac) if n % 2 else (case.mac, case.admin)
            mime, data = ("image/png", test_hub.tiny_png()) if n % 10 == 0 else (
                "text/plain", f"UniPaste sample {n} 🍇".encode())
            route = "/v1/events?since=" + rev
            status, rev, _, _ = case.request("POST", "/v1/clip", sender, data, mime, {"If-Match": rev})
            case.assertEqual(status, 204)
            case.assertEqual(case.request("GET", route, receiver), (200, rev, data, mime))
            case.assertEqual(case.request("GET", route, sender)[:3], (204, rev, b""))
        print(f"PASS {rounds} round trips, {rounds*3} isolated requests in {monotonic()-start:.2f}s")
    finally:
        case.doCleanups()

if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 1000)
