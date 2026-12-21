# 工作站布局修复范围

2026-12-21 补充，用户要求收窄详情抽屉。基于 7e1ced5，仅将 BenchStatusPanel.vue 的最大宽度从 1080px 调至 760px，列间距从 30px 调至 24px，并更新进度记录。字段、数据和交互保持原样。

基线为 aa65241，已保留该提交的容器响应式修复。用户授权优化截图中的工作站页面。

## 问题与处理

- 本机 5173 开发服务缓存了旧版 BenchStatusPanel 样式，新模板未匹配样式。通过独立冷启动和发布构建核对，再刷新正式开发入口。
- 配置栏依靠隐藏的横向滚动，窄窗口看不到后半部分入口。改为动作分组和可伸缩的配置网格。
- 参数行在侧栏占宽后拥挤。按组件实际可用宽度排列，保留七项指标和详情抽屉。
- 视口使用固定窗口高度扣减，未计入底部区。改为由页面剩余空间分配，窄屏允许必要的纵向滚动。
- 用户补充要求美化动力参数详情抽屉。调整标题、分组、数值与单位、逐轮表格和滚动，保留全部原有字段及真实性标识。

## 登记文件

允许修改四个显示组件。

- apps/sim-workstation/src/modules/dashboard/views/BenchDeck.vue
- apps/sim-workstation/src/modules/dashboard/views/BenchStatusPanel.vue
- apps/sim-workstation/src/modules/dashboard/views/BenchViewport.vue
- apps/sim-workstation/src/modules/dashboard/views/DashboardView.vue

验证与记录文件。

- docs/verification/workstation-layout-aa65241/scope.md
- docs/verification/workstation-layout-aa65241/report.md
- docs/verification/workstation-layout-aa65241/evidence/ 内的截图、检查脚本与日志
- docs/progress.md

不更改 API、状态仓库、传感器数据、控制流程及后端。当前 platform_state.json 的既有运行变更和未跟踪 frontend 产物保留。

## 检查

工作站现有全部前端测试、类型检查及发布构建。浏览器核对浅深主题、单车及四车模式、侧栏展开与折叠、1920×1080、1440×900、1280×800、1024×768 和窄屏。不发起车辆控制或写入任务，使用当前只读遥测验证呈现。检查配置入口、参数详情、责任链、业务概览和键盘可达性。
