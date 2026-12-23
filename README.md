# YOLO Dental Lesion Detection

基于 **Vue 3 + FastAPI + YOLOv8** 的牙齿病变辅助识别工作区，提供影像检测、人工复核、病例管理、报告导出和可选 AI 文字辅助功能。

面向 Windows 单人单工作区使用，可在本机访问，也可由本人通过可信局域网的电脑、手机和平板访问。同一时间只有一个浏览器编辑会话，其余会话只读。授权设备共享工作区数据，不是多用户隔离系统。

检测结果仅供辅助参考，不能替代专业牙科医生诊断。

## 主要功能

- **影像检测**：PNG/JPEG 单张或批量上传，每批最多 50 张；单模型、双模型对比及可选 CLAHE 增强；查看规范原图、实际入模图、检测结果图和检测明细。
- **影像浏览**：缩放、滑动对比、桌面悬浮放大镜和类别显示筛选。双模型结果独立保存，不自动合并检测框。
- **人工复核**：确认、改类、排除与恢复；电脑支持新增矩形、移动和调整大小，以及当前编辑会话内的撤销重做。草稿自动同步，正式结果通过“提交复核”保存，原始预测保持只读。
- **患者与病例**：患者档案、病例保存与重开、筛选、任务历史、回收与恢复。重开病例读取已保存快照，不重新运行模型。
- **报告与导出**：结果图、Word、ZIP 和批量报告；报告绑定对应结果版本，历史报告不自动覆盖。
- **建议与对话**：本地建议及可选 AI 文字建议、版本化对话。AI 不接收牙片图片，连接和密钥由主机管理。
- **偏好与维护**：检测、显示和对话偏好；主机工具提供备份、校验、恢复、模型登记及访问安全管理。

手机和平板支持浏览、上传、检测、保存、下载和轻量复核；矩形新增、移动及大小调整限电脑使用。

## 技术组成

| 部分 | 技术 |
| --- | --- |
| 前端 | Vue 3、TypeScript、Vite、Vue Router、Pinia |
| 界面与画布 | Reka UI、Lucide、Konva / vue-konva、自定义 CSS |
| 后端 | FastAPI、Python 业务服务 |
| 数据 | SQLite、工作区内的影像及报告文件 |
| 推理 | PyTorch、YOLOv8、自定义模型运行库 |

前端构建后由 Python 服务同源提供页面与 API。日常使用不需要启动 Node.js 或 Vite 开发服务器。

## 模型与识别类别

| 模型 | 用途 | 权重路径 |
| --- | --- | --- |
| YOLOv8m C2f-Faster-lite | 默认优化模型 | `models/final_candidates/yolov8m_c2f_faster_lite_1280_full/weights/best.pt` |
| YOLOv8m 原始结构 | 基础检测与对比 | `models/final_candidates/yolov8m_1280_full/weights/best.pt` |

识别类别为 `Caries`（龋齿）、`Periapical_Lesion`（根尖周病变）、`Impacted`（阻生牙）。

优化模型依赖配套自定义运行库，部署时保留兄弟目录 `../yolov8-train`。当前固定运行库提交为 `0970a7f5064f8f023209aacfcaa7864aa9e23ba9`；源码来源为 [Gravity-2333/yolov8-train](https://github.com/Gravity-2333/yolov8-train)。不要以任意版本的同名包替换配套源码。模型权重需另行准备，不能假定源码仓库包含全部权重。

## 环境准备

在项目根目录打开 PowerShell。当前环境基线：

- Windows x64，Python 3.10.20。
- Node.js 24.14.0、npm 11.12.1；兼容范围以 `frontend/package.json` 为准。
- Python 依赖使用 `requirements-api-win-cu121.lock`，前端使用 `frontend/package-lock.json`。
- CPU 可执行检测，兼容的 NVIDIA GPU 可加速。当前 Python 锁文件包含 CUDA 12.1 构建的 PyTorch，不是独立的 CPU 精简依赖集。

新建环境示例（先确认 `python` 指向上述 Python 版本）：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-api-win-cu121.lock
.\.venv\Scripts\python.exe -m pip check
```

以下示例沿用 `.venv`。已有可用环境时，将解释器路径替换为实际路径即可。每步成功后再执行下一步。

## 首次配置与构建

### 1. 构建业务前端

```powershell
.\scripts\build_frontend.ps1 -Python '.\.venv\Scripts\python.exe'
```

脚本依次安装锁定前端依赖、导出 API 契约、生成类型、执行类型检查、构建并校验产物。输出目录为 `frontend/dist`。已安装匹配依赖时，可加 `-SkipInstall` 跳过安装。

业务构建使用 `npm run build:application`；普通 `npm run build` 生成布局预览，不能用于正式业务启动。修改前端源码后需重新构建，已有 `dist` 不会自动更新。

### 2. 设置访问密码

在主机交互式终端执行，按提示输入至少 12 字符的密码：

```powershell
.\.venv\Scripts\python.exe scripts/setup_access_password.py
```

首次配置自动生成工作区所有者身份。已配置密码时无需重复执行，此工具不会覆盖已有配置。

### 3. 初始化空白工作区

选择父目录已存在、目标目录尚不存在的绝对路径，例如先自行准备 `D:\Dental`：

```powershell
.\.venv\Scripts\python.exe scripts/initialize_workspace.py --target 'D:\Dental\workspace-v13'
```

初始化创建 v13 工作区。已有工作区无需重复初始化；启动不会自动升级数据库。工作区所有者须与主机密码配置一致。

## 启动与停止

在项目根目录启动：

```powershell
.\start_project.bat -Workspace 'D:\Dental\workspace-v13' -Python '.\.venv\Scripts\python.exe'
```

默认使用 `frontend/dist`，监听本机 `127.0.0.1:8007`。打开 [本机工作区](http://127.0.0.1:8007)，输入访问密码登录。启动前会检查工作区、前端产物、模型和端口；检查失败时先处理输出的问题。

可用 `-Port` 指定端口，或用 `-FrontendDist` 指定已构建的业务前端目录。登录后默认只读，需要修改时点击“获取编辑权限”。

在另一个终端请求正常停止：

```powershell
.\stop_project.bat -Workspace 'D:\Dental\workspace-v13' -Python '.\.venv\Scripts\python.exe'
```

停止命令使用实际运行的工作区目录。请求受理不等于已经退出，应等待启动终端退出和端口释放；正在执行的后台任务可能需要先安全结束。

## 基本使用流程

1. 登录后获取编辑权限，在检测工作台新建或选择患者。
2. 选择模型与参数，上传 PNG/JPEG，点击“开始检测”。
3. 查看任务状态、影像和结果明细；批量任务逐张处理。
4. 按需保存病例，或进入“复核此模型”修改结果并提交复核。
5. 导出对应版本的结果图、Word 或 ZIP，在病例档案中查看病例、报告与历史。

自动保存完整病例默认关闭；人工复核草稿的自动同步不等于正式提交。存在草稿时，按页面提示提交复核或明确选择导出已有正式版本。

## 局域网访问

电脑运行服务，手机和平板用浏览器访问同一工作区。先停止本机实例，再以实际网卡地址启动，避免同一工作区同时运行多个服务。

下面的 IP 和来源地址只是示例，需替换为实际值：

```powershell
.\scripts\start_workbench.ps1 `
  -Workspace 'D:\Dental\workspace-v13' `
  -Python '.\.venv\Scripts\python.exe' `
  -Port 8007 `
  -LanAddress '192.168.1.20' `
  -AllowedClients @('192.168.1.20/32', '192.168.1.21/32')
```

电脑与设备均打开 `http://电脑IP:8007`，手机中的 `127.0.0.1` 不指向电脑。设备须能互相访问，Windows 防火墙需允许指定可信网络内的服务连接。

当前采用局域网 HTTP，无需安装客户端或证书；HTTP 不加密传输，仅用于可信网络。项目不提供公网部署。访问密码不等于编辑权限，接管编辑后原会话转为只读。

## 数据与备份

- 工作区由 `-Workspace` 显式指定，保存数据库、影像、病例、草稿、报告和对话等数据。
- 主机密码配置位于用户目录下的 `YOLO-Dental-Lesion-Detection/security/password.json`，保存密码哈希，不属于工作区备份。
- 病例、报告等回收操作使用应用回收站；永久清理由主机维护流程处理，不自动定期删除。
- 备份包含业务数据与必要偏好，不包含模型、运行环境、API 密钥、访问密码或登录会话。
- 恢复只写入不存在的新目录，不覆盖合并当前工作区。恢复校验与切换后按提示重启。

运行中可通过主机工具创建备份：

```powershell
.\.venv\Scripts\python.exe scripts/host_maintenance.py --workspace 'D:\Dental\workspace-v13' backup
```

其他维护命令及参数可通过 `scripts/host_maintenance.py --help` 查看。

## 项目结构

```text
frontend/
  src/app/                  应用入口、路由、整体布局
  src/pages/                页面组合
  src/features/             检测、复核、病例、报告、对话与设置
  src/shared/               API 客户端、公共组件和工具
  src/styles/               设计变量与基础样式
  dist/                     业务前端构建产物
src/dental_detection/
  api/                      FastAPI 入口与路由
  schemas/                  接口数据结构
  services/                 业务服务
  *.py                      推理、存储、复核、备份与主机管理
models/                     模型权重与配置
scripts/                    构建、启停、预检与维护工具
tests/                      Python 测试
assets/                     示例与静态素材
docs/api/                   OpenAPI 契约
docs/项目计划/              设计、实施与验收记录
start_project.bat           启动入口
stop_project.bat            停止入口
```

## 开发检查与验证范围

前端静态检查：

```powershell
cd frontend
npm run typecheck
npm run lint
npm run lint:css
npm run lint:imports
```

行为测试按项目验收清单选择明确用例，不默认全目录执行。例如，在 `frontend` 中运行 `npm run test:select -- CI03 CI42`，检查检测工作台和设置交互；测试使用隔离数据，不使用真实病例。

项目已有本机模型、业务流程和浏览器验证记录，但不代表全部设备或全部场景均已验收。全新 Windows 安装、手机和平板实机联测、正式工作区副本试用当前仍为暂跳过、未执行。截图中的窄屏模拟不能替代实机验证。

## 项目文档

- [SPEC.md](SPEC.md)：产品目标、边界与验收标准。
- [实施计划](docs/项目计划/实施计划.md)：阶段任务与当前进度。
- [架构与数据契约](docs/项目计划/架构与数据契约.md)：数据、接口与状态约定。
- [界面与部署验收](docs/项目计划/界面与部署验收.md)：界面和部署检查要求。
- [LOG-INDEX.md](LOG-INDEX.md)：施工记录索引；详细过程见 [LOG.md](LOG.md)。
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)：第三方依赖与许可说明。
