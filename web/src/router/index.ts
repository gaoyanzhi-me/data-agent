import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      name: 'chat',
      component: () => import('@/views/ChatView.vue'),
      meta: { title: '对话查询' },
    },
    {
      path: '/history',
      name: 'history',
      component: () => import('@/views/HistoryView.vue'),
      meta: { title: '历史对话' },
    },
    {
      path: '/session/:sessionId',
      name: 'session-detail',
      component: () => import('@/views/SessionDetailView.vue'),
      meta: { title: '会话详情' },
    },
  ],
})

export default router
