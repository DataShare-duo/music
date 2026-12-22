<script setup lang="ts">
import { ref } from 'vue'
import { usePersonal } from '../stores/personal'

const personal = usePersonal()
defineProps<{ importLegacy?: boolean }>()
const mode = ref<'login' | 'register' | 'recover'>('login')
const email = ref('')
const password = ref('')
const recovery = ref('')
const code = ref('')
const pending = ref<{ email: string; registration_id: string }>()
const busy = ref(false)
const error = ref('')
const imported = ref(false)
const secure = window.isSecureContext

function cancelRegistration() {
  pending.value = undefined
  mode.value = 'login'
}

async function submit(resend = false) {
  if (!secure || busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (pending.value && !resend) {
      const { email, registration_id } = pending.value
      await personal.signIn('verify', { email, registration_id, code: code.value })
      pending.value = undefined
    } else if (mode.value === 'register') {
      pending.value = await personal.sendCode(email.value, password.value)
      code.value = ''
      return
    } else if (mode.value === 'recover') {
      await personal.signIn('recover', {
        email: email.value,
        password: password.value,
        recovery_code: recovery.value,
      })
    } else {
      await personal.signIn('login', { email: email.value, password: password.value })
    }
    password.value = ''
    recovery.value = ''
    code.value = ''
    mode.value = 'login'
  } catch (problem) {
    error.value = (problem as Error).message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="account-form" aria-label="听见账号">
    <div v-if="personal.email" class="account-actions">
      <span>{{ personal.email }}</span>
      <button
        v-if="importLegacy"
        class="outline"
        :disabled="personal.busy"
        @click="
          personal.importDesktop().then(() => {
            imported = !personal.error
          })
        "
      >
        导入本机记录
      </button>
      <span v-if="importLegacy && imported" role="status">本机记录已合并</span>
      <button class="outline" @click="personal.logout()">退出登录</button>
    </div>
    <div v-if="personal.logoutPending" class="account-actions">
      <span role="status">等待联网完成退出，个人空间已关闭</span>
      <button class="outline" :disabled="personal.busy" @click="personal.load()">重试</button>
    </div>
    <div v-else-if="personal.accountStatus === 'unavailable'" class="account-actions">
      <span role="status">暂时无法检查登录状态</span>
      <button class="outline" :disabled="personal.busy" @click="personal.load()">重试</button>
      <button v-if="importLegacy && !personal.email" class="outline" @click="personal.logout()">
        清除本机登录
      </button>
    </div>
    <p v-else-if="!personal.email && personal.accountStatus === 'checking'" role="status">
      正在检查登录状态
    </p>
    <template v-else-if="!personal.email">
      <h1>我的音乐空间</h1>
      <p>登录后同步收藏、喜欢、最近播放与搜索历史</p>
      <p v-if="!secure">请通过 HTTPS 打开站点以登录个人空间</p>
      <form v-else @submit.prevent="submit()">
        <template v-if="pending">
          <p>验证码已发送到 {{ pending.email }}</p>
          <label
            >六位验证码
            <input
              v-model="code"
              inputmode="numeric"
              autocomplete="one-time-code"
              pattern="[0-9]{6}"
              maxlength="6"
              required
            />
          </label>
        </template>
        <template v-else>
          <label
            >邮箱 <input v-model.trim="email" type="email" autocomplete="username" required
          /></label>
          <label
            >{{ mode === 'recover' ? '新密码' : '密码' }}
            <input
              v-model="password"
              type="password"
              minlength="12"
              maxlength="128"
              :autocomplete="mode === 'login' ? 'current-password' : 'new-password'"
              required
            />
          </label>
          <label v-if="mode === 'recover'"
            >恢复码
            <input v-model.trim="recovery" type="password" minlength="32" maxlength="32" required />
          </label>
        </template>
        <p v-if="error" role="alert">{{ error }}</p>
        <div class="account-actions">
          <button type="submit" class="primary" :disabled="busy">
            {{
              pending
                ? '验证邮箱'
                : mode === 'register'
                  ? '发送验证码'
                  : mode === 'recover'
                    ? '重置密码'
                    : '登录'
            }}
          </button>
          <button
            v-if="pending"
            type="button"
            class="outline"
            :disabled="busy"
            @click="submit(true)"
          >
            重新发送
          </button>
          <button
            v-if="pending || mode !== 'login'"
            type="button"
            class="outline"
            :disabled="busy"
            @click="cancelRegistration"
          >
            返回登录
          </button>
          <template v-else>
            <button type="button" class="outline" :disabled="busy" @click="mode = 'register'">
              邮箱注册
            </button>
            <button type="button" class="outline" :disabled="busy" @click="mode = 'recover'">
              找回密码
            </button>
          </template>
        </div>
      </form>
    </template>
    <p v-if="personal.error && !personal.active" role="status">{{ personal.error }}</p>
    <div v-if="personal.recoveryCode" class="modal">
      <section role="dialog" aria-modal="true" aria-label="保存恢复码">
        <h2>保存恢复码</h2>
        <p>此码用于重置密码，请妥善保存</p>
        <p>
          <code>{{ personal.recoveryCode }}</code>
        </p>
        <button class="primary" @click="personal.recoveryCode = ''">已保存</button>
      </section>
    </div>
  </section>
</template>

<style scoped>
.account-form {
  max-width: 39rem;
  margin: 1rem 0 2rem;
}
.account-form h1 {
  margin: 0 0 0.8rem;
}
.account-form form {
  display: grid;
  gap: 0.9rem;
  max-width: 27rem;
  margin-top: 1rem;
}
.account-form label {
  display: grid;
  gap: 0.35rem;
}
.account-form input {
  padding: 0.65rem 0.8rem;
  border: 1px solid #aa9589;
  border-radius: 0.65rem;
  width: 100%;
}
.account-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.6rem;
}
</style>
