# P5-01 隔离Python环境 PC32

2026-10-25：使用uv0.11.6与已有CPython3.10.20在artifacts/P5-01/python-environment-20261025-190548/venv创建独立环境，pyvenv.cfg确认include-system-site-packages=false。未改现有Conda环境，也未启动服务。

按requirements-api-win-cu121.lock安装（包含P0候选锁），使用现有PyPI/PyTorch索引与精确版本、uv的unsafe-best-match策略对应pip额外索引候选搜索；不改变锁定版本，也不宣称源产物逐文件哈希锁。安装解析88包，通过缓存复用和跨盘复制完成。安装时一次网络重试后成功，不是无网络安装证据。

uv pip check报告88包依赖兼容。freeze按规范化包名逐项与两份锁文件合并结果比较，88项完全相等且无额外包。新环境运行当前preflight检查已有application工件，21项通过，API契约ac740d1836d6b6fe40c768dc0a8977c36b9e4e98a354ef8db837b80b66250a14匹配。未读取工作区、监听端口或实际CPU/CUDA推理。

证据目录内manifest.json记录输入锁摘要，create.log/install.log/check.log/freeze.txt/preflight.json/preflight.stderr/PC32.json保存结果。首次freeze在普通沙箱中因uv缓存ACL失败，空清单断言失败；提升权限后仅重读freeze并核对，无重复安装/预检。

性能/兼容性当前PC01—29及PC32共30，PC32替换PC31，PC31及PC30历史证据保留，不称覆盖等价。其他五类不变。

边界：同一台已有CUDA/GPU及基础Python的Windows机器，通过新venv隔离包；不能据此证明全新无GPU机器、不同Windows版本、Python安装器、证书、防火墙或完整首次安装。CPU模型加载、空白库初始化/启动整链尚未在此新环境运行。仍不关闭P5-01，不切正式入口，不更新README。此环境可供后续限定验证使用，保留而不删除。


后续证据：2026-10-25 [PC33新环境CPU推理](P5-01新环境CPU推理.md)在本环境完成一次默认优化模型副本的合成图CPU实际推理；不改变PC32自身仅安装/预检的范围，不冒充新Windows机器。


2026-11-10 清理决定：用户授权按当前进度回收测试产物，替代上文的长期保留环境安排。PC32、PC33、PC35的历史报告与锁文件保留，测试venv清理。日常验证用mamba yolo环境；相关执行脚本使用调用它的Python解释器。需要再次取得干净安装证据时，按锁文件临时重建隔离环境，验收后清理；现有环境运行不代表干净安装通过。P5未完成门禁保持不变。
