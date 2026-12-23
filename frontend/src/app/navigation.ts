import { FolderOpen, ScanLine, Settings, SquarePen } from '@lucide/vue'

export const navigation = [
  { path: '/workbench', title: '检测工作台', icon: ScanLine, description: '上传影像与查看检测' },
  { path: '/cases', title: '病例档案', icon: FolderOpen, description: '保存、检索与重开' },
  { path: '/review', title: '结果复核', icon: SquarePen, description: '框编辑与版本确认' },
  { path: '/settings', title: '偏好设置', icon: Settings, description: '检测与工作区偏好' },
] as const
