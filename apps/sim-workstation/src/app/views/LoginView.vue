<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { loginPlatform, safeInternalRedirect } from '../platformAuth'
import { useSystemStore } from '../../modules/system/stores/system'

const route = useRoute()
const router = useRouter()
const system = useSystemStore()
const userId = ref('')
const credential = ref('')
const busy = ref(false)
const error = ref('')
const redirectTo = computed(() => safeInternalRedirect(route.query.redirect))
if (route.query.authError === 'auth-unavailable') error.value = '登录状态暂时无法核验，请检查管理服务与 Redis 后重试。'
if (route.query.authError === 'sso-unavailable') error.value = '单点登录服务暂不可用。请确认登录状态后重试。'

async function submit() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  const user = userId.value.trim()
  let proof = credential.value
  credential.value = ''
  try {
    const session = await loginPlatform(user, proof)
    if (!session.authenticated || !session.user?.id) throw new Error('平台没有返回有效登录会话。')
    system.bindSessionActor(session.user.id)
    userId.value = session.user.id
    void system.loadUsers().catch(() => undefined)
    await router.replace(redirectTo.value)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '登录失败，请稍后重试。'
  } finally {
    proof = ''
    busy.value = false
  }
}
</script>

<template>
  <main class="login-screen">
    <section class="login-card" aria-labelledby="login-title" :aria-busy="busy">
      <p class="kicker">AW-HIL · 测试管理平台</p>
      <h1 id="login-title">登录</h1>
      <p class="intro">使用已有平台身份登录。登录状态由服务端 Redis 校验，有效期 15 天。</p>
      <form @submit.prevent="submit">
        <label for="platform-user">用户编号</label>
        <input id="platform-user" v-model="userId" autocomplete="username" required maxlength="128"
          :disabled="busy" placeholder="管理员已登记的用户编号" />
        <label for="platform-credential">运行凭据</label>
        <input id="platform-credential" v-model="credential" type="password" autocomplete="off" required
          minlength="43" maxlength="128" :disabled="busy" placeholder="管理员签发的既有运行凭据" />
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <button type="submit" :disabled="busy">{{ busy ? '正在验证…' : '登录平台' }}</button>
      </form>
      <p class="note">凭据不会写入浏览器存储。没有凭据时请联系管理员。</p>
    </section>
  </main>
</template>

<style scoped>
.login-screen{position:fixed;inset:0;z-index:20000;display:grid;place-items:center;overflow:auto;padding:24px;box-sizing:border-box;background:#0b1120;color:#f8fafc;font:14px/1.7 system-ui,"Microsoft YaHei",sans-serif}
.login-card{width:min(100%,460px);padding:36px;border:1px solid #334155;border-radius:10px;background:#111827;box-sizing:border-box}
.kicker{color:#60a5fa;letter-spacing:2px;font-size:12px}.intro,.note{color:#94a3b8}.note{font-size:12px;margin-top:22px}h1{margin:8px 0 16px;font-size:26px}
form{display:flex;flex-direction:column;gap:8px;margin-top:24px}label{margin-top:10px}
input{width:100%;box-sizing:border-box;background:#0b1120;border:1px solid #475569;border-radius:5px;padding:11px 12px;color:#f8fafc;font:inherit}
input:focus{outline:2px solid #3b82f6;outline-offset:2px}button{margin-top:16px;padding:11px;color:#fff;background:#2563eb;border:0;border-radius:5px;font:inherit;cursor:pointer}button:disabled{opacity:.6;cursor:wait}.error{color:#fca5a5}
</style>
