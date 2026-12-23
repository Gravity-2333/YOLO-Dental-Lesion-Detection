# P5-01 新环境CPU推理 PC33

2026-10-25：使用PC32新建Python3.10.20/88包精确锁环境，复制默认优化权重到新隔离目录，调用现有probe_host_model.py进行一次离线CPU检查。子进程禁止socket连接/DNS，YOLO_OFFLINE=true、YOLO_AUTOINSTALL=false、CUDA_VISIBLE_DEVICES=-1，缓存/临时/模型输出均指向本次目录；不是恶意权重沙箱。

输入固定64×64灰色合成图，imgsz1280/conf0.25/iou0.7，模型任务detect，三类映射与C2fFasterLite自定义模块检查通过，模型实际设备cpu、输出形状/有限值及前后运行库身份核对通过。子进程11.859秒包括导入/加载/推理/校验，不是单图纯推理基准或临床精度证据。

原模型及副本SHA均保持05a1fbafd1fde4f02fff37e5a8cca6985785930dcdc0c53104466a7313323692。证据artifacts/P5-01/cpu-new-environment-20261025-190924/{manifest.json,PC33.json,probe-result.json,stdout.log,stderr.log}；精确解释器、源码运行库/包版本由probe-result记录。

PC33替换PC32，性能/兼容性维护清单PC01—29及PC33共30；旧PC32环境安装/预检证据保留，不称覆盖等价。其余类别不变，没有重跑前轮安装、API业务或50张批次。

边界：仍是同一台有GPU的Windows机器，显式CPU并隐藏CUDA可见性；没有证明物理无GPU机器的安装、第二模型在本新环境的推理、真实影像质量、浏览器检测保存或性能稳定性。未改权重/代码/依赖锁或真实数据，未启动7860/服务，不更新README，P5-01仍未整体通过。


2026-10-28 PC35通过：PC32隔离Python3.10.20环境加载原始结构模型副本，以64×64灰色合成输入执行imgsz1280 CPU推理。子进程禁网络/自动安装，CUDA不可见，类别/输出/实际CPU设备及前后运行库身份检查通过，原权重和副本SHA256均保持a60650a68cc7b179de19097085e5e25484ba262481f6b56282a6139c1275a946。整个子进程14.313秒，不是纯推理基准。证据artifacts/P5-01/cpu-original-20261028-092326/{PC35.json,probe-result.json,stdout.log,stderr.log}。runtime_sha256与PC33相同（6a84c55415bf36da81672ef08adf0742c55c2cef026b26e8f4b070140b27054c），两种现有模型已有同一隔离venv的CPU证据；PC33沿用历史结果，未重跑。PC35替换PC34，性能/兼容性仍30，其他类别不变。不是全新Windows、物理无GPU机器、GPU或临床质量证明。
