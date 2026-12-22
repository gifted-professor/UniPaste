# UniPaste

Copy text or a screenshot on one Mac and paste on another over your private Tailscale network. One logged-in, awake Mac runs the relay. On iPhone and iPad, use the mobile web page to send or receive explicitly. The current interface is in Simplified Chinese.

## Source preview

Use macOS 14 or later with Apple command line tools providing the macOS 15.4 SDK or newer and system Python 3.9+. Tested on Apple Silicon. The host needs the Tailscale CLI and [private HTTPS Serve](https://tailscale.com/kb/1312/serve). Allow only trusted devices to access TCP 47362. Keep Funnel off.

On each Mac, in a terminal as the signed-in user, run

```sh
git clone https://github.com/gifted-professor/UniPaste.git
cd UniPaste
```

1. Run `./setup.py host` on the relay Mac. Confirm to enable login items and automatic sync. The host prints its HTTPS address.
2. Run `./setup.py join` on a second Mac. Enter the full address. After the build, choose **配对新设备** (pair a device) from the host's menu bar clipboard icon. Enter the displayed code in the other Mac's terminal. Each code lasts two minutes and works once.
3. For each mobile device, generate a fresh code, scan the host QR and enter the code in Safari. If using Add to Home Screen, add the page before pairing and enter the code in the installed web app.
4. Allow paste access for automatic sync on each Mac. On mobile, **复制到本机** receives the latest item. **粘贴** or **选图** prepares text or a picture and **发送** sends it.

## Operation

- Receiving replaces the destination clipboard. The relay holds one item in memory for up to 120 seconds. It does not erase system clipboards. Offline copies are not queued. After reconnecting, copy again.
- Plain text up to 1 MiB and static PNG up to 8 MiB are supported. Large images may be resized. No file transfer or rich formatting.
- **暂停自动同步** pauses one Mac. Pause before handling private content. **断开所有其他设备** on the host revokes all peers.
- Run `./setup.py status` to check authentication without reading clipboard contents. Use `./setup.py start` to resume a configured installation.
- Run `./setup.py archive` to stop this installation and retain its data in a private archive. This also removes the matching Serve route on the host. Archives contain credentials. To rejoin, archive the client first, then run `./setup.py join` again.
- The app is built and signed locally. Run `./check.sh` in a logged-in macOS desktop session to build and run tests on independent pasteboards. Set `BROWSER_PYTHON` to a Playwright-enabled interpreter to include the mobile browser test.

Read [security and privacy](../SECURITY.md) before sharing access. Licensed under [MIT](../LICENSE).
