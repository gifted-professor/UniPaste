# 隐私与安全 / Privacy and security

UniPaste 适用于自己控制的设备。所有配对设备共享同一个剪贴板，可以读取最近内容，也能发送内容替换其他 Mac 的剪贴板。请只扫描自己中转 Mac 显示的二维码，核对完整的主机地址。不要把配对码、终端输出、真实剪贴板、私有网址或配置目录贴到公开 Issue。

- 使用自己的 Tailscale 私有 HTTPS。中转需要处理明文内容，信任边界包括中转 Mac、其本地用户和所有配对设备。没有应用层端到端加密。
- Mac 在当前用户的应用支持目录保存权限为 0600 的凭据文件，浏览器在本站点的本地存储中保存登录凭据。中转设备表保存验证摘要、设备名与角色。归档也包含这些信息。
- 拒绝敏感内容属于尽力过滤，存在误判与漏判。暂停不会清空上一次传输。系统自带的通用剪贴板、输入法、剪贴板历史工具独立于 UniPaste。
- 设备丢失时，先从自己的 Tailscale 网络移除它，再在中转 Mac 上执行「断开所有其他设备」。中转主机失陷时请停用服务并在可信主机重新配对。
- 报告问题请使用虚构样本。若 GitHub 仓库启用了私密漏洞报告，可通过 Security 页面提交。切勿在公开讨论中分享凭据或真实内容。

Use only with devices you control. Any paired peer can read the latest item and replace a Mac clipboard. The relay processes plaintext in memory. Transport uses private Tailscale HTTPS, with no application-level end-to-end encryption. Mac keys are private files, and browser credentials are stored in site storage. An archive contains secrets.

Filtering is best effort. Pause sync before copying private content. If a device is lost, remove it from the tailnet and revoke peers on the host. Never post clipboard samples, pairing codes, credentials, private addresses or configuration directories in a public issue. Use synthetic examples and a private security report where available.
