# P4-01 局域网HTTP接入

2026-10-27按用户确认实施：电脑部署，手机和平板访问同一局域网HTTP地址。移动设备无需安装程序或证书。HTTPS以后按需启用，现有独立实现保留。

## 启动与预检

默认不加LAN参数时仍只监听127.0.0.1。使用实际电脑局域网IP、对应来源网段和已初始化/升级的工作区，例如：

```powershell
python scripts/preflight.py --frontend-dist frontend/dist --workspace D:\DentalData --host 192.168.1.20 --port 8001 --lan-http --allow-client 192.168.1.0/24
python scripts/start_api.py --frontend-dist frontend/dist --workspace D:\DentalData --host 192.168.1.20 --port 8001 --lan-http --allow-client 192.168.1.0/24
```

以上路径/IP是示例，替换为本机真实值；frontend/dist须是当前application构建。手机/平板及电脑均访问 `http://192.168.1.20:8001`。主机网卡地址、局域网互通及Windows对应私有网络端口放行仍须满足；脚本不自动修改防火墙。局域网监听绑定明确IP，不绑定所有网卡/公网。停止仍使用原主机停止命令和实际工作区。

## 扩展边界

ApiConfig集中维护transport/scheme/Cookie和允许来源；request_allowed两种LAN模式共用实际来源、Host/Origin校验，忽略代理转发头。HTTP会话使用HttpOnly/SameSite Cookie，不设置Secure；HTTPS设置Secure。密码、CSRF、租约、业务路由、SQLite和前端API均共用。

以后需要HTTPS时将启动模式换为互斥的 `--lan-https` 并提供既有 `--tls-cert/--tls-key/--tls-ca` 参数，沿用相同来源配置、业务与数据；URL改为https后需重新登录，不承诺浏览器跨协议保留会话。无需迁移数据库或重写核心功能。没有执行自动升级/重定向，也不在HTTP模式读取证书。

前端三处UUID调用统一使用getRandomValues构造UUID v4，适配普通HTTP没有randomUUID的情况；幂等键、标签页ID和框ID格式不变，不把这些ID用作登录凭据。

## 本轮验证

AC36/37新HTTP登录/编辑租约/登出及网段外伪造转发头拒绝均通过；首次执行在完成2例后因沙箱临时目录清理PermissionError退出1，记录为断言通过但工具收尾失败，不重复跑用例。AC34/35既有HTTPS两例通过且进程退出0。API选择AC36/37替换AC04/07，仍30例，历史证据保留。

CI01/CI04通过，其中CI04仅提供getRandomValues、不提供randomUUID，验证未知保存结果重试仍保持原幂等键。首次Vitest因沙箱spawn EPERM未运行用例，授权后2例通过。类型检查、目标ESLint、格式化、7Python AST及独立application构建通过：artifacts/P4-01/lan-http-application-20261027。无API schema变化，无数据迁移。

实际手机/平板和真实LAN网络链尚未验收；这些自动结果不冒充实机证据。本轮未修改真实服务、密码、数据、防火墙或README。后续重点是移动端响应式/触控和可用功能，证书不阻挡该工作。


2026-10-27 EV28通过：全新合成工作区、新venv、真实start_api --lan-http绑定WLAN地址10.73.58.111:8012，仅允许10.73.58.111/32。电脑自身经该网卡地址读取application网页、登录、确认HTTP Cookie与构建契约、读取空患者列表成功；私有shutdown退出0，端口及控制标记释放。证据artifacts/P4-04/ev28-20261027-120923/EV28.json，build_id application-20261027040537825。未改防火墙，未获取编辑租约/写业务数据，未连接其他设备；此结果不证明跨设备LAN互通。构建不含随后心跳挂起竞态修复，本例不覆盖生命周期。E2E28/30，EV17仍未通过，其他类别不变。
