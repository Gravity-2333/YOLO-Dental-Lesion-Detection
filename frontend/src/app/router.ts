import { createRouter, createWebHistory } from 'vue-router'
import WorkbenchPage from '@/pages/WorkbenchPage.vue'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/workbench' },
    { path: '/workbench', component: WorkbenchPage, meta: { title: '检测工作台' } },
    {
      path: '/cases',
      component: () => import('@/pages/CasesPage.vue'),
      meta: { title: '病例档案' },
    },
    {
      path: '/review',
      component: () => import('@/pages/ReviewPage.vue'),
      meta: { title: '结果复核' },
    },
    {
      path: '/settings',
      component: () => import('@/pages/SettingsPage.vue'),
      meta: { title: '偏好设置' },
    },
    {
      path: '/:pathMatch(.*)*',
      component: () => import('@/pages/NotFoundPage.vue'),
      meta: { title: '页面未找到' },
    },
  ],
})

const removeTitleHook = router.afterEach((route) => {
  document.title = `${typeof route.meta.title === 'string' ? route.meta.title : '工作区'} · 牙齿病变辅助识别`
})
if (import.meta.hot) import.meta.hot.dispose(removeTitleHook)
