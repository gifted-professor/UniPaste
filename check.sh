#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
./build.sh
/usr/bin/python3 -B -m unittest discover -s tests -v
/usr/bin/python3 -B tests/stress.py 2000
swiftc -swift-version 5 -parse-as-library mac/Pasteboard.swift tests/PasteboardTest.swift -o build/pb-test
build/pb-test
/usr/bin/python3 -B tests/engine.py
if [[ -n "${BROWSER_PYTHON:-}" ]]; then
    "$BROWSER_PYTHON" -B tests/browser.py
else
    echo "Optional browser test skipped. Set BROWSER_PYTHON to a Playwright-enabled interpreter."
fi
