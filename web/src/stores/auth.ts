import { defineStore } from 'pinia'
import { ref, computed } from 'vue'

export const useAuthStore = defineStore('auth', () => {
  const token = ref(localStorage.getItem('token') || '')
  const username = ref(localStorage.getItem('username') || '')

  const isLoggedIn = computed(() => !!token.value)

  function login(name: string, pwd: string): boolean {
    // 模拟登录：用户名和密码都至少3位
    if (name.length >= 3 && pwd.length >= 3) {
      const fakeToken = 'mock_token_' + Date.now()
      token.value = fakeToken
      username.value = name
      localStorage.setItem('token', fakeToken)
      localStorage.setItem('username', name)
      return true
    }
    return false
  }

  function logout() {
    token.value = ''
    username.value = ''
    localStorage.removeItem('token')
    localStorage.removeItem('username')
  }

  return { token, username, isLoggedIn, login, logout }
})
