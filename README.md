# UniPaste

**在一台 Mac 上复制，到另一台 Mac 直接粘贴。** 两台电脑可以相隔很远，只要能通过自己的 Tailscale 网络相连。iPhone 和 iPad 用 Safari 收发文字和图片。

[English guide](docs/English.md) · [隐私与安全](SECURITY.md) · [MIT 许可](LICENSE)

<p>
  <img src="docs/pairing.png" width="260" alt="手机上输入一次性配对码">
  <img src="docs/phone.png" width="260" alt="手机剪贴板的接收、选图与发送按钮">
</p>

| 设备 | 用法 |
| --- | --- |
| 中转 Mac | 保持登录与唤醒。菜单栏应用负责剪贴板同步，独立后台服务负责配对和转发。 |
| 其他 Mac | 自动收发。按 ⌘C 后，等另一端收到，再按 ⌘V。可以在菜单栏暂停。 |
| iPhone、iPad | 点「复制到本机」接收，或点「粘贴」「选图」再点「发送」。网页不会在后台读取系统剪贴板。 |

## 开始使用

当前为源码预览版，界面为简体中文。建议先用普通文字测试。每台 Mac 需要 macOS 14 或更新版本、带 macOS 15.4 或更新 SDK 的 Xcode 命令行工具，以及系统 Python 3.9 或更高版本。已在 Apple Silicon 上测试，Intel Mac 尚未实测。

各设备需能访问同一 [Tailscale](https://tailscale.com/download) 私有网络。中转 Mac 需要可用的 Tailscale CLI 和 [Tailscale Serve](https://tailscale.com/kb/1312/serve) 私有 HTTPS。请先在自己的网络中启用相应功能，允许设备访问主机 TCP 47362。无需服务器、公网端口或 SSH。

在每台 Mac 的终端中获取源码，然后按角色安装。安装过程会在本机编译和临时签名，使用当前登录用户，无需 sudo。

```sh
git clone https://github.com/gifted-professor/UniPaste.git
cd UniPaste
```

### 1. 选一台经常在线的 Mac

```sh
./setup.py host
```

确认后会启用登录启动和自动同步。终端会显示私有 HTTPS 地址。中转只监听本机回环端口 47361，通过 Tailscale Serve 的 47362 端口供其他设备使用。安装器会拒绝占用已有同端口规则。请勿开启公网 Funnel。

### 2. 加入另一台 Mac

```sh
./setup.py join
```

输入中转 Mac 显示的完整 HTTPS 地址。编译结束后，在中转 Mac 菜单栏点剪贴板图标 → **配对新设备**，把 8 位配对码输入另一台 Mac 的终端。输入不会回显。每个码限一次，2 分钟内有效，新码会替代旧码。

若系统询问粘贴权限，请根据需要允许 UniPaste。需要自动发送时，把系统设置里 UniPaste 的「从其他 App 粘贴」设为允许。只会处理连接后新复制的内容。

### 3. 加入 iPhone 或 iPad

在中转 Mac 重新选择「配对新设备」。用相机扫描二维码，在 Safari 输入 8 位码。二维码只包含服务地址。若希望从主屏幕打开，建议先「添加到主屏幕」，再从新图标进入配对。不同浏览器和独立网页应用可能各自保存登录状态。

接收时，如果浏览器拦截直接写入，页面会提供再次点按或长按拷贝的方式。收到的图片可能需要再点一次「复制」。

## 使用边界

- 仅传输纯文字（最多 1 MiB）和静态图片（PNG 最多 8 MiB、单边最多 8192 像素、总计最多 16777216 像素）。手机会按需缩小图片，色彩可能略有变化。文件、视频、富文本格式及多项选择不参与同步。
- 每次收到内容都会替换本机剪贴板。连续复制只保留最新项。两台 Mac 同时复制时可能各自保留本地内容，稍后重新复制即可。
- 中转在内存中保留最新一条，最长 120 秒。过期不会清除设备上的系统剪贴板。重连、唤醒或恢复同步后请重新复制。离线期间不会排队补发。
- 每台配对设备都能访问同一个剪贴板。隐私过滤只能识别部分敏感文本和密码管理器标记，无法识别截图里的秘密。**复制密码、密钥、隐私图片前请先暂停源 Mac 的自动同步。**

## 管理与排障

| 操作 | 方法 |
| --- | --- |
| 检查连接和授权 | `./setup.py status` 使用隔离通道检查身份，不会读取剪贴板。 |
| 恢复启动 | `./setup.py start` 复用安装。如果首次安装中 Serve 未就绪，完成网络配置后执行。 |
| 断开设备 | 手机右上角可取消本机配对。中转 Mac 的「断开所有其他设备」会撤销其他 Mac 和浏览器的授权并清空中转。 |
| 停用并保留副本 | `./setup.py archive` 只处理由此安装器创建的项目，停用登录项并将程序、配置与凭据移入私有归档。中转端还会检查并关闭本项目的 Serve 路由。归档含密钥，请勿上传。 |
| 重新配对一台 Mac | 在该客户端执行归档后再运行 `./setup.py join`。归档本身不会撤销服务端登记。 |
| 查看私有地址 | 在中转 Mac 点「配对新设备」，或运行 `tailscale serve status`。 |

应用装在 `~/Applications/UniPaste.app`，数据位于 `~/Library/Application Support/UniPaste`。登录项在 `~/Library/LaunchAgents`，应用为 `local.unipaste.client`，中转为 `local.unipaste.hub`。普通退出只退出菜单栏应用，中转仍会运行。安装器不会覆盖已有安装。中转归档后重新安装会生成新身份，请为其他设备重新配对。

## 开发与验证

`./build.sh` 仅编译和签名，不安装。登录 macOS 桌面后运行 `./check.sh`，用独立剪贴板和临时回环服务测试，无需连接真实设备。测试目录在 `tests/.scratch`，不进入 Git。

可选的网页测试需要 Python Playwright 和 Chrome 或 Playwright Chromium。设置 `BROWSER_PYTHON` 为安装了 Playwright 的解释器路径再运行 `./check.sh`。网页测试使用模拟剪贴板。仅运行服务端检查可用 `python3 -B -m unittest discover -s tests -v`。

[GitHub Actions 模板](docs/checks.yml.example) 可按需复制到 `.github/workflows/checks.yml`。模板在 Linux 上执行服务端与安装器测试，在 macOS 上编译应用和测试代码。独立剪贴板实测仍需在已登录的图形桌面运行。
