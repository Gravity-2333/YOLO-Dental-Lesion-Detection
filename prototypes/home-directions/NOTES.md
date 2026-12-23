# 首页设计实验

用户已选定釉白方向。本目录为独立 Vue 首页原型，正式应用不受影响。

## 本地查看

从此目录执行 `./start-preview.ps1`，浏览器访问 http://127.0.0.1:8028/ 。关闭终端或 Ctrl+C 停止。
依赖复用项目 frontend/node_modules，不额外安装包，不接入正式路由、API 或工作区。
当前入口只展示釉白方案。

页脚切换四种预览状态。按钮支持示例详情、病例列表、模拟文件选择；文件不会上传，也不运行推理。页面刷新会重置模拟状态。

## 文件与素材

- src/App.vue：釉白首页与状态切换。
- src/RecordList.vue：模拟最近记录。
- src/PrototypeDialog.vue：原生对话框与模拟操作，支持 Escape 关闭。
- src/style.css：外观与响应式布局。
- assets/panorama.jpg：复制自项目 assets/branding/real-dental-panorama-test-00021.jpg，来源说明沿用该目录 README。所有列表数据虚构，影像未做检测。
- vite.config.mjs / tsconfig.json：独立预览、构建与类型检查。

从项目根目录构建：
`node frontend/node_modules/vite/bin/vite.js build --config prototypes/home-directions/vite.config.mjs --configLoader native`

类型检查：
`node frontend/node_modules/vue-tsc/bin/vue-tsc.js -p prototypes/home-directions/tsconfig.json --noEmit`

本原型仅用于选择视觉方向；不代表正式首页业务已实现或实机验收通过。
