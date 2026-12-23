# P2复核适配真实HTTP联调

2026-10-18。状态：BI87限定范围通过，真实服务已停止；临床页面仍未接入。仅隔离服务/真实Vue会话逻辑，非用户浏览器页面验收。

## 问题与方案

组件请求替身未覆盖真实sessionController的网络故障generation递增，不能把同权限retry直接当实际连接恢复。本轮BI87以真实Uvicorn、真实会话/租约/草稿/正式API联调当前TypeScript服务：克隆已停止的合成EV04证据fixture，不重跑模型；丢弃一次已成功commit的HTTP响应，验证旧实例stale；initialize重新握手并读回，规范内容一致后以同一editor/历史建立新会话，再验证旧CAS409与正常后续提交/历史/原始不变。

| 文件 | 职责 |
|---|---|
| scripts/clone_p2_review_fixture.py | 只允许固定获准EV04合成源，检查链接/用户/终态，写锁屏障下SQLite backup和资产复制至不存在的新fixture；不覆盖源 |
| frontend/verification/reviewNetworkHarness.ts | 真实sessionController/API/上下文/editor/同步/提交，Vue effectScope，无DOM、传输仅本机；Cookie仅进程内且不记录 |
| frontend/scripts/run-review-network.mjs | 明确BI87入口，通过Vite SSR加载TS，固定内部端口与工件根，清理Vite监听器 |
| frontend/tsconfig.verification.json | 对联调入口及其真实依赖单独严格类型检查 |

新构建只为当前服务握手提供一致构建元数据，用户7860预览入口不变；内部8003只作本轮fixture。API原始任务/患者身份由实际读取确定，场景不修改真实工作区、不发外部AI、不产生新推理。

## 测试类别与数量

BI87为后端集成（真实HTTP持久化/会话与CAS），替换BI28单纯存储CAS拒绝；新版包含旧CAS409/不改草稿，并增加真实客户端失联行为。后端仍30/30，旧源码证据保留，其余单元30/组件17/API30/人工11/性能26不变。不因用了Node再拆类别或新增E2E。

功能/夹具准备完整后，静态检查，再只跑BI87。服务及进程生命周期必须按真实PID核对，不杀未知进程；用独立克隆，原EV04证据不得改写。未测页面/浏览器/真设备的限制后补。


## 实际结果（2026-10-18 15:22）

独立副本ev04-review-bi87-20261018-152058完成BI87。真实sessionController与统一client，经内存Cookie适配访问本机Uvicorn：登录/握手/租约→实际草稿PUT→commit成功后丢一次响应→generation递增/连接unconfirmed/旧提交stale且不能retry→initialize重新读取CSRF/session/application/lease→正式和草稿规范内容相同后用同一editor/历史建新作用域→旧revision PUT返回409且草稿不变/会话generation不误变→新修改正常提交→历史仍含前一次正式revision，原始结果不变。

本链2次commit均为不同编辑的正式提交，没有因未知响应盲重POST。一个真实409。两模型raw在客户端摘要和SQL原始payload/content_sha256逐行相等；5资产登记及实际文件摘要完全相同。源→副本：1任务/1病例/2raw/2case_results/5assets均不变，review_revisions2→4，病例指向第二次正式revision。SQLite integrity/FK通过，原源库SHA256仍190289fc7bc26b19b3266e52b9d25de0d216cc3fbfbd7a440910f58e2e72ecbd，未触发新检测任务或推理。

成功证据artifacts/P2-05/review-network/20261018-152058/{clone,result,verification}.json；完整克隆工件在P2-04/workbench-runtime/ev04-review-bi87-20261018-152058。当前application构建application-20261018071855152在artifacts/P2-04/review-network-application-20261018，canonical接口摘要一致，60运行包许可保留。联调入口经Vite SSR执行真实TS源码，effectScope无DOM；当前application页面仍未引用复核适配模块，不能把此链当成已发布临床UI。

严格verification类型检查、ESLint、格式、Python AST及application build通过。没有新依赖、API/后端业务/schema修改；用户7860布局预览没有替换。

## 失败、清理与真实恢复入口

第一次复制（ev04-review-bi87-20261018-151847）仅因历史backups归档的读取权限失败，保留部分目录；联调不需旧备份，复制器随后排除backups及旧writer-lock，源不改，生成新副本。

首轮实际链20261018-151915在已受理commit后的恢复阶段失败：harness误把refresh当作重新核对租约。源码核实refresh仅延长认证，实际恢复应initialize重新读构建与租约；改联调流程，没有改业务来迎合测试。保留该failure及已提交克隆。已登记PID104132/会话20616停止并核对后，新建独立副本从原始证据再执行同一BI87通过，不在失败副本继续追加伪装初态。最终PID108404/会话98711停止，两个PID不存在，8003无监听；Vite SSR server由finally关闭，Cookie仅进程内且已清空，工件不含令牌/密码响应。

## 当前后端清单与限制

BI87替换BI28。当前后端BI02；BI15/6；BI53；BI54；BI60；BI61；BI62；BI63；BI64；BI65；BI70；BI72；BI73；BI74；BI77；BI78；BI79；BI80；BI81；BI82；BI83；BI84；BI85；BI86；BI87。25ID加BI15额外5场景=30。BI28源码和历史保留；新链实际409覆盖该近期风险，不额外计API/E2E。其他单元30/组件17/API30/人工11/性能26不变。

Cookie是Node内存适配，未验证真实浏览器Cookie行为、Vue临床页面、路由守卫、真实输入设备或真实断网所有位置。只注入一个成功响应丢失，不等于所有网络故障组合；原有推理数据复用，不是模型回归。此链用显式initialize恢复，不证明前台自动恢复已生效。

静态复核还发现sessionLifecycle仅在内部recheck标志或自身心跳异常后initialize；业务请求若先使connection=unconfirmed/lease=null，普通tick可能不发心跳而持续只读，需下一轮按既定断网恢复契约核实/修复，不能把本轮手动恢复冒充自动恢复。

四页外观问题仍待用户答复；页面/完整会话恢复协调、离页/模型切换、完整P2门禁/P3—P5继续。README及真实工作区/模型不改。


2026-10-18 15:29补充：前述sessionLifecycle的实时connection触发缺口已修复；当前BI87由真实可见生命周期tick自动恢复，不再手动initialize，成功工件20261018-152749。原20261018-152058手动链证据保留，不改写历史。详情见[自动重核施工卡](P2-前台业务失联自动重核.md)，仍不代表真实浏览器/设备验收。
