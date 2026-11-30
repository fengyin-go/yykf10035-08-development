import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import RoutePublicationView from '@/views/RoutePublicationView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    // 固定路径要排在 /:moduleKey 前面，否则会被动态段吃掉
    { path: '/route_alert/:alertId/publication', name: 'route-publication', component: RoutePublicationView, props: true },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
