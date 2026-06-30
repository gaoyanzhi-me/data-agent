import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { title: '登录', noAuth: true },
    },
    {
      path: '/',
      name: 'chat',
      component: () => import('@/views/ChatView.vue'),
      meta: { title: '对话查询', requiresAuth: true },
    },
    {
      path: '/history',
      name: 'history',
      component: () => import('@/views/HistoryView.vue'),
      meta: { title: '历史对话', requiresAuth: true },
    },
    {
      path: '/session/:sessionId',
      name: 'session-detail',
      component: () => import('@/views/SessionDetailView.vue'),
      meta: { title: '会话详情', requiresAuth: true },
    },
    {
      path: '/chart/:taskId',
      name: 'chart',
      component: () => import('@/views/ChartView.vue'),
      meta: { title: '图表分析', requiresAuth: true },
    },
  ],
})

// 路由守卫
router.beforeEach((to, _from, next) => {
  // 设置页面标题
  document.title = (to.meta.title as string) || 'Data Agent'

  const token = localStorage.getItem('token')

  // 已登录访问登录页 → 跳转首页
  if (to.path === '/login' && token) {
    return next('/')
  }

  // 需要登录的页面 → 未登录跳转登录页
  if (to.meta.requiresAuth && !token) {
    return next('/login')
  }

  next()
})

export default router
