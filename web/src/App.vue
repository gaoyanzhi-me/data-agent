<template>
  <el-container class="app-container">
    <el-aside width="260px" class="app-sidebar">
      <div class="sidebar-header">
        <h2 class="logo">⚡ Data Agent</h2>
      </div>
      <el-menu
        :default-active="activeMenu"
        router
        class="sidebar-menu"
        background-color="#001529"
        text-color="#ffffffb3"
        active-text-color="#fff"
      >
        <el-menu-item index="/">
          <el-icon><ChatDotRound /></el-icon>
          <span>对话查询</span>
        </el-menu-item>
        <el-menu-item index="/history">
          <el-icon><Clock /></el-icon>
          <span>历史对话</span>
        </el-menu-item>
      </el-menu>
    </el-aside>
    <el-main class="app-main">
      <router-view />
    </el-main>
  </el-container>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()
const activeMenu = computed(() => {
  if (route.path.startsWith('/session')) return '/history'
  return route.path
})
</script>

<style scoped>
.app-container {
  height: 100vh;
}
.app-sidebar {
  background-color: #001529;
  overflow-y: auto;
}
.sidebar-header {
  padding: 20px 24px;
  border-bottom: 1px solid #ffffff1a;
}
.logo {
  color: #fff;
  font-size: 18px;
  margin: 0;
  white-space: nowrap;
}
.sidebar-menu {
  border-right: none;
}
.app-main {
  background: #f5f7fa;
  padding: 0;
  overflow: hidden;
}
</style>
