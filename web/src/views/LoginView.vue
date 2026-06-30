<template>
  <div class="login-page">
    <div class="login-overlay"></div>
    <div class="login-container">
      <!-- ========== 左侧品牌区 ========== -->
      <div class="login-brand">
        <div class="login-brand-header">
          <div class="login-brand-icon">
            <svg viewBox="0 0 1024 1024" width="36" height="36" fill="none" xmlns="http://www.w3.org/2000/svg">
              <rect width="1024" height="1024" rx="220" fill="#EEF2FF"/>
              <path d="M512 240c176.731 0 320 71.634 320 160s-143.269 160-320 160S192 588.366 192 500c0-88.366 143.269-160 320-160z" fill="#4F46E5"/>
              <path d="M192 496v176c0 88.366 143.269 160 320 160s320-71.634 320-160V496" stroke="#4F46E5" stroke-width="52" stroke-linecap="round"/>
              <path d="M192 336v160c0 88.366 143.269 160 320 160s320-71.634 320-160V336" stroke="#6366F1" stroke-width="52" stroke-linecap="round"/>
              <path d="M680 280l128-96v96" stroke="#4F46E5" stroke-width="48" stroke-linecap="round" stroke-linejoin="round"/>
              <path d="M680 184l128 96" stroke="#4F46E5" stroke-width="48" stroke-linecap="round"/>
            </svg>
          </div>
          <div class="login-brand-title-group">
            <span class="login-brand-name">智慧数仓</span>
            <span class="login-brand-en">AI-Powered Data Intelligence</span>
          </div>
        </div>
        <div class="login-brand-body">
          <h2 class="login-brand-tagline">自然语言，洞察数据</h2>
          <p class="login-brand-desc">
            基于大模型的智能数据查询助手，用对话的方式探索你的业务数据，
            让每个人都成为数据分析师。
          </p>
          <div class="login-features">
            <div class="feature-item">
              <span class="feature-icon">💬</span>
              <div class="feature-text">
                <span class="feature-title">自然语言查询</span>
                <span class="feature-desc">中文提问，自动生成 SQL</span>
              </div>
            </div>
            <div class="feature-item">
              <span class="feature-icon">📊</span>
              <div class="feature-text">
                <span class="feature-title">智能图表</span>
                <span class="feature-desc">一键可视化分析结果</span>
              </div>
            </div>
            <div class="feature-item">
              <span class="feature-icon">🧠</span>
              <div class="feature-text">
                <span class="feature-title">语义理解</span>
                <span class="feature-desc">精准匹配字段与指标</span>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- ========== 右侧登录卡片 ========== -->
      <div class="login-card">
        <h2 class="login-welcome">欢迎回来</h2>
        <p class="login-subtitle">登录以继续使用 智慧数仓</p>

        <el-form
          ref="formRef"
          :model="form"
          :rules="rules"
          class="login-form"
          @keyup.enter="handleLogin"
        >
          <div class="form-group">
            <label>用户名</label>
            <div class="input-wrapper">
              <span class="input-icon">
                <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>
                </svg>
              </span>
              <input
                v-model="form.username"
                type="text"
                placeholder="请输入用户名"
                autocomplete="username"
              >
            </div>
          </div>

          <div class="form-group">
            <label>密码</label>
            <div class="input-wrapper">
              <span class="input-icon">
                <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                  <rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>
                </svg>
              </span>
              <input
                v-model="form.password"
                :type="showPassword ? 'text' : 'password'"
                placeholder="请输入密码"
                autocomplete="current-password"
              >
              <button
                type="button"
                class="toggle-pwd"
                @click="showPassword = !showPassword"
                :title="showPassword ? '隐藏密码' : '显示密码'"
              >
                <svg v-if="showPassword" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/>
                </svg>
                <svg v-else viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/>
                </svg>
              </button>
            </div>
          </div>

          <div class="form-extra">
            <label class="checkbox-label">
              <input type="checkbox" v-model="rememberMe"> 记住我
            </label>
            <a href="#" class="forgot-link" @click.prevent>忘记密码？</a>
          </div>

          <button
            type="button"
            class="btn-login"
            :disabled="loading"
            @click="handleLogin"
          >
            {{ loading ? '登录中...' : '登 录' }}
          </button>
        </el-form>

        <div class="login-divider"><span>或使用以下方式登录</span></div>

        <div class="social-login-list">
          <button class="social-login-btn" @click.prevent>
            <svg viewBox="0 0 24 24" width="20" height="20"><path fill="#07C160" d="M8.691 2.188C3.891 2.188 0 5.476 0 9.53c0 2.212 1.17 4.203 3.002 5.55a.59.59 0 0 1 .213.665l-.39 1.48c-.019.07-.048.141-.048.213 0 .163.13.295.29.295a.326.326 0 0 0 .167-.054l1.903-1.114a.864.864 0 0 1 .717-.098 10.16 10.16 0 0 0 2.837.403c.276 0 .543-.027.811-.05-.857-2.578.157-4.972 1.932-6.446 1.703-1.415 3.882-1.98 5.853-1.838-.576-3.583-4.196-6.348-8.596-6.348zM5.785 5.991c.642 0 1.162.529 1.162 1.18a1.17 1.17 0 0 1-1.162 1.178A1.17 1.17 0 0 1 4.623 7.17c0-.651.52-1.18 1.162-1.18zm5.813 0c.642 0 1.162.529 1.162 1.18a1.17 1.17 0 0 1-1.162 1.178 1.17 1.17 0 0 1-1.162-1.178c0-.651.52-1.18 1.162-1.18z"/></svg>
            微信
          </button>
          <button class="social-login-btn" @click.prevent>
            <svg viewBox="0 0 24 24" width="20" height="20"><path fill="#12B7F5" d="M21.394 15.317a14.678 14.678 0 0 1-.96-1.492c-.157-.282-.307-.568-.435-.844-.153-.33-.206-.65-.206-.65s.324-1.095.642-1.948c.184-.493.327-.954.327-1.267 0 0-.002-.044-.006-.126.226-.324.397-.789.397-1.324 0-1.002-.489-1.812-1.182-1.94 0 0 .074-.458.074-1.096 0-1.185-.474-2.52-2.052-2.52-1.343 0-1.706.552-1.894.79-1.692-.805-5.462-.818-7.42-.01-.163-.183-.466-.78-1.89-.78-1.577 0-2.05 1.335-2.05 2.52 0 .638.073 1.096.073 1.096C3.9 4.39 3.41 5.2 3.41 6.202c0 .535.171 1 .397 1.324a1.2 1.2 0 0 0-.006.126c0 .313.143.774.328 1.267.317.853.641 1.948.641 1.948s-.053.32-.206.65c-.128.276-.278.562-.435.844a14.677 14.677 0 0 1-.96 1.492C2.06 16.83 1.877 18.07 2.08 18.807c.307 1.123 1.622 1.296 1.622 1.296.997 1.269 3.531 2.088 8.298 2.088 4.767 0 7.302-.819 8.299-2.088 0 0 1.314-.173 1.62-1.296.204-.737.02-1.978-1.088-2.636-.148-.088-.298-.172-.437-.251v-.003z"/></svg>
            QQ
          </button>
          <button class="social-login-btn" @click.prevent>
            <svg viewBox="0 0 24 24" width="20" height="20"><path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92a5.06 5.06 0 0 1-2.2 3.32v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.1z"/><path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"/><path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"/><path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"/></svg>
            Google
          </button>
        </div>

        <p class="login-footer-text">
          登录即代表您同意 <a href="#" @click.prevent>《用户协议》</a> 和 <a href="#" @click.prevent>《隐私政策》</a>
        </p>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const authStore = useAuthStore()
const formRef = ref<FormInstance>()
const loading = ref(false)
const showPassword = ref(false)
const rememberMe = ref(false)

const form = reactive({
  username: 'admin',
  password: 'admin123',
})

const rules: FormRules = {
  username: [
    { required: true, message: '请输入用户名', trigger: 'blur' },
    { min: 3, message: '用户名至少 3 位', trigger: 'blur' },
  ],
  password: [
    { required: true, message: '请输入密码', trigger: 'blur' },
    { min: 3, message: '密码至少 3 位', trigger: 'blur' },
  ],
}

function handleLogin() {
  if (!formRef.value) return
  formRef.value.validate((valid) => {
    if (!valid) return

    loading.value = true
    setTimeout(() => {
      const success = authStore.login(form.username, form.password)
      loading.value = false
      if (success) {
        ElMessage.success(`欢迎回来，${form.username}`)
        router.push('/')
      } else {
        ElMessage.error('用户名或密码不符合要求')
      }
    }, 300)
  })
}
</script>

<style scoped>
/* ============================== */
/*  变量 / Reset                   */
/* ============================== */
*,
*::before,
*::after {
  box-sizing: border-box;
  margin: 0;
  padding: 0;
}

/* ============================== */
/*  全屏背景                       */
/* ============================== */
.login-page {
  position: fixed;
  inset: 0;
  background: url('/login.png') center / cover no-repeat;
}

.login-overlay {
  position: absolute;
  inset: 0;
  background: linear-gradient(
    90deg,
    rgba(255, 255, 255, 0.75) 0%,
    rgba(255, 255, 255, 0.35) 35%,
    rgba(255, 255, 255, 0) 70%
  );
}

/* ============================== */
/*  左右布局容器                    */
/* ============================== */
.login-container {
  position: relative;
  z-index: 2;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  height: 100%;
  max-width: 1340px;
  margin: 0 auto;
  padding: 80px 80px 40px;
  gap: 0;
}

/* ============================== */
/*  左侧品牌区                     */
/* ============================== */
.login-brand {
  flex: 1;
  color: #16325c;
  padding-right: 20px;
}

.login-brand-header {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 28px;
}

.login-brand-icon {
  width: 56px;
  height: 56px;
  border-radius: 20px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  background: linear-gradient(135deg, #6366f1, #4f46e5);
  box-shadow: 0 2px 12px rgba(79, 70, 229, 0.3);
}

.login-brand-title-group {
  display: flex;
  flex-direction: column;
  line-height: 1.3;
}

.login-brand-name {
  font-size: 22px;
  font-weight: 700;
  letter-spacing: 3px;
  text-shadow: 0 2px 8px rgba(0, 0, 0, 0.15);
  color: #16325c;
}

.login-brand-en {
  font-size: 11px;
  font-weight: 500;
  letter-spacing: 2px;
  opacity: 0.65;
  text-transform: uppercase;
  color: #16325c;
}

.login-brand-body {
  max-width: 600px;
}

.login-brand-tagline {
  color: #12345b;
  font-size: 42px;
  font-weight: 800;
  letter-spacing: 3px;
  line-height: 1.3;
  margin-bottom: 14px;
}

.login-brand-desc {
  color: #55708f;
  font-size: 14px;
  line-height: 1.8;
  margin-bottom: 28px;
}

/* ============================== */
/*  特性卡片                       */
/* ============================== */
.login-features {
  display: flex;
  flex-direction: row;
  gap: 16px;
}

.feature-item {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 10px 12px;
  border-radius: 14px;
  transition: all 0.25s cubic-bezier(0.4, 0, 0.2, 1);
  cursor: default;
}

.feature-item:hover {
  background: rgba(255, 255, 255, 0.4);
  transform: translateX(4px);
}

.feature-icon {
  font-size: 28px;
  flex-shrink: 0;
}

.feature-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.feature-title {
  font-size: 14px;
  font-weight: 700;
  letter-spacing: 1px;
  color: #16325c;
}

.feature-desc {
  font-size: 12px;
  opacity: 0.7;
  color: #55708f;
}

/* ============================== */
/*  右侧登录卡片                    */
/* ============================== */
.login-card {
  width: 390px;
  flex-shrink: 0;
  background: rgba(255, 255, 255, 0.88);
  border-radius: 28px;
  backdrop-filter: blur(12px);
  border: 1px solid rgba(255, 255, 255, 0.5);
  padding: 36px 34px;
  box-shadow: 0 25px 80px rgba(30, 80, 120, 0.18);
}

.login-welcome {
  font-size: 24px;
  font-weight: 800;
  color: #1e293b;
  margin-bottom: 6px;
}

.login-subtitle {
  font-size: 14px;
  color: #64748b;
  margin-bottom: 28px;
}

/* ============================== */
/*  表单样式（覆盖 Element Plus）   */
/* ============================== */
.login-form :deep(.el-form-item) {
  margin-bottom: 0;
}

.login-form :deep(.el-form-item__error) {
  padding-left: 4px;
  font-size: 12px;
}

.form-group {
  margin-bottom: 18px;
}

.form-group label {
  display: block;
  font-size: 13px;
  font-weight: 600;
  color: #1e293b;
  margin-bottom: 6px;
}

.input-wrapper {
  position: relative;
  display: flex;
  align-items: center;
}

.input-wrapper .input-icon {
  position: absolute;
  left: 14px;
  display: flex;
  align-items: center;
  pointer-events: none;
  z-index: 1;
  color: #94a3b8;
}

.input-wrapper input {
  width: 100%;
  height: 48px;
  border: 1.5px solid #e0e7ef;
  border-radius: 10px;
  padding: 0 44px 0 42px;
  font-size: 14px;
  transition: all 0.25s cubic-bezier(0.4, 0, 0.2, 1);
  background: #f8fafc;
  outline: none;
  color: #1e293b;
  font-family: inherit;
}

.input-wrapper input::placeholder {
  color: #b0bec5;
}

.input-wrapper input:focus {
  border-color: #2563eb;
  background: #fff;
  box-shadow: 0 0 0 4px rgba(37, 99, 235, 0.06);
}

.toggle-pwd {
  position: absolute;
  right: 12px;
  background: none;
  border: none;
  cursor: pointer;
  display: flex;
  align-items: center;
  padding: 4px;
  transition: all 0.25s cubic-bezier(0.4, 0, 0.2, 1);
  color: #94a3b8;
}

.toggle-pwd:hover {
  color: #64748b;
}

.form-extra {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 24px;
  font-size: 13px;
}

.checkbox-label {
  display: flex;
  align-items: center;
  gap: 6px;
  color: #64748b;
  cursor: pointer;
}

.checkbox-label input[type="checkbox"] {
  width: 16px;
  height: 16px;
  accent-color: #2563eb;
  cursor: pointer;
}

.forgot-link {
  color: #2563eb;
  text-decoration: none;
  font-weight: 500;
}

.forgot-link:hover {
  text-decoration: underline;
}

/* ============================== */
/*  登录按钮                       */
/* ============================== */
.btn-login {
  width: 100%;
  height: 48px;
  background: linear-gradient(135deg, #3b82f6, #2563eb);
  box-shadow: 0 12px 30px rgba(37, 99, 235, 0.35);
  color: white;
  border: none;
  border-radius: 10px;
  font-size: 16px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.25s cubic-bezier(0.4, 0, 0.2, 1);
  letter-spacing: 2px;
  font-family: inherit;
}

.btn-login:hover {
  background: #1d4ed8;
  transform: translateY(-1px);
  box-shadow: 0 8px 24px rgba(37, 99, 235, 0.35);
}

.btn-login:active {
  transform: scale(0.98);
}

.btn-login:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

/* ============================== */
/*  分割线 + 第三方登录             */
/* ============================== */
.login-divider {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 24px 0 20px;
  color: #94a3b8;
  font-size: 13px;
}

.login-divider::before,
.login-divider::after {
  content: '';
  flex: 1;
  height: 1px;
  background: #e2e8f0;
}

.login-divider span {
  white-space: nowrap;
}

.social-login-list {
  display: flex;
  justify-content: center;
  gap: 12px;
  margin-bottom: 20px;
}

.social-login-btn {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 10px 20px;
  border: 1.5px solid #e0e7ef;
  background: white;
  border-radius: 10px;
  cursor: pointer;
  font-size: 13px;
  font-weight: 500;
  color: #1e293b;
  transition: all 0.25s cubic-bezier(0.4, 0, 0.2, 1);
  font-family: inherit;
}

.social-login-btn:hover {
  border-color: #2563eb;
  box-shadow: 0 4px 12px rgba(37, 99, 235, 0.1);
  transform: translateY(-1px);
}

.login-footer-text {
  text-align: center;
  font-size: 12px;
  color: #94a3b8;
  line-height: 1.6;
}

.login-footer-text a {
  color: #2563eb;
  text-decoration: none;
  font-weight: 500;
}

.login-footer-text a:hover {
  text-decoration: underline;
}

/* ============================== */
/*  响应式                         */
/* ============================== */
@media (max-width: 860px) {
  .login-container {
    flex-direction: column;
    padding: 20px 10px;
    justify-content: center;
    gap: 18px;
  }

  .login-brand {
    padding-right: 0;
    text-align: center;
  }

  .login-brand-header {
    justify-content: center;
  }

  .login-brand-body {
    max-width: 100%;
  }

  .login-features {
    align-items: center;
  }

  .feature-item {
    width: 100%;
    max-width: 360px;
    text-align: left;
    margin: 0 auto;
  }

  .login-brand-tagline {
    font-size: 28px;
  }

  .login-brand-desc {
    font-size: 13px;
  }

  .login-card {
    width: 100%;
    max-width: 420px;
    padding: 32px 24px;
    margin: 0 auto;
  }
}

@media (max-width: 480px) {
  .login-container {
    padding: 12px;
    gap: 12px;
  }

  .login-features {
    flex-direction: column;
  }

  .login-brand-tagline {
    font-size: 22px;
  }

  .social-login-list {
    flex-wrap: wrap;
  }
}
</style>
