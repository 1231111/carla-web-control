<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { bindEditorIdentity, clearEditorIdentity, editorIdentityRequest, exchangeEditorSso, getEditorToken,
  readAndClearEditorSsoCode, SCENE_SESSION_EXPIRED_EVENT, type EditorIdentity } from './editorIdentity'
import SourceModelLibrary from './SourceModelLibrary.vue'

const identity = ref<EditorIdentity | null>(null), loading = ref(true), busy = ref(false), sourceModels = ref(new URLSearchParams(window.location.search).get('models') === '1')
const userId = ref(''), credential = ref(''), error = ref(''), entered = ref(false), mountedUser = ref('')
const controller = new AbortController()
const router = useRouter()
let bootstrapRevision = 0
let expiryTimer: ReturnType<typeof setTimeout> | undefined
function accept(value: EditorIdentity) {
  if (value.authenticated) {
    try { bindEditorIdentity(value.userId!, value.token) }
    catch (cause) { identity.value = null; throw cause }
  }
  identity.value = value
  clearTimeout(expiryTimer)
  if (value.authenticated) {
    entered.value = true; mountedUser.value = value.userId || ''; userId.value = mountedUser.value
    if ((value.mode === 'sso' || value.mode === 'trusted-proxy') && typeof value.expiresInSeconds === 'number') {
      expiryTimer = setTimeout(() => { identity.value = null; entered.value = false; error.value = '平台会话已过期，请重新登录。当前编辑内容仍保留。' }, Math.max(0, value.expiresInSeconds) * 1000)
    }
  }
}
async function refresh() {
  loading.value = true; error.value = ''
  try { accept(await editorIdentityRequest('GET', undefined, controller.signal)) }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '场景身份检查失败'; identity.value = null }
  finally { loading.value = false }
}
async function login() {
  if (busy.value) return
  busy.value = true; error.value = ''
  const submitted = { userId: userId.value.trim(), credential: credential.value }
  credential.value = ''
  try {
    if (entered.value && submitted.userId !== mountedUser.value) throw new Error('当前编辑内容属于原用户，请先用原用户重新登录并保存，再退出更换身份。')
    accept(await editorIdentityRequest('POST', submitted, controller.signal))
  }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '场景登录失败' }
  finally { submitted.credential = ''; busy.value = false }
}
async function logout() {
  if (busy.value) return
  if (!window.confirm('退出场景登录将关闭当前编辑内容。请确认已保存场景。')) return
  busy.value = true; error.value = ''
  try { accept(await editorIdentityRequest('DELETE', undefined, controller.signal)); clearEditorIdentity(); entered.value = false; mountedUser.value = '' }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '退出场景会话失败' }
  finally { busy.value = false }
}
async function start() {
  const revision = ++bootstrapRevision
  const code = readAndClearEditorSsoCode()
  if (code === null) {
    if (getEditorToken()) return refresh()
    identity.value = { authenticated: false }
    loading.value = false
    return
  }
  const returnHash = window.location.hash
  loading.value = true; error.value = ''
  let result: EditorIdentity | undefined, failure: Error | undefined
  try { result = await exchangeEditorSso(code, controller.signal) }
  catch (cause) { failure = cause instanceof Error ? cause : new Error('主平台单点登录失败') }
  try {
    // The first history cleanup precedes the exchange. Initial lazy routing can
    // still restore its captured fragment, so settle and clean Router state too.
    if (!controller.signal.aborted) {
      await router.isReady()
      if (!controller.signal.aborted) {
        const route = router.currentRoute.value
        const codes = new URLSearchParams(route.hash.slice(1)).getAll('sso_code')
        if (codes.length) {
          if (codes.length === 1 && codes[0] !== code) throw new Error('场景入口已变化，请从主平台重新打开。')
          const rejected = await router.replace({ path: route.path, query: route.query, hash: returnHash })
          if (rejected || new URLSearchParams(router.currentRoute.value.hash.slice(1)).has('sso_code')) throw new Error('场景入口导航未完成。')
        }
      }
    }
  } catch {
    // A rejected navigation must not expose the consumed fragment or be treated
    // as a successful cleanup; do not bypass the guard or repeat the exchange.
    if (!controller.signal.aborted) readAndClearEditorSsoCode()
    failure ??= new Error('场景入口导航未完成，请从主平台重新打开。')
  }
  if (controller.signal.aborted || revision !== bootstrapRevision) return
  try {
    if (failure) throw failure
    accept(result!)
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '主平台单点登录失败'; identity.value = null }
  finally { loading.value = false }
}
function expired() {
  bootstrapRevision++
  clearEditorIdentity()
  identity.value = { authenticated: false }
  entered.value = false
  mountedUser.value = ''
  loading.value = false
  error.value = '登录会话已失效，请重新登录。'
}
onMounted(start)
onMounted(() => window.addEventListener(SCENE_SESSION_EXPIRED_EVENT, expired))
onBeforeUnmount(() => {
  bootstrapRevision++
  controller.abort(); clearTimeout(expiryTimer); credential.value = ''
  window.removeEventListener(SCENE_SESSION_EXPIRED_EVENT, expired)
})
</script>

<template>
  <div v-if="entered" class="identity-ready">
    <div class="identity-toolbar" aria-label="场景编辑身份">
      <span>{{ identity?.name || mountedUser }} · {{ identity?.mode === 'trusted-proxy' ? '受信入口' : identity?.role === 'viewer' ? '只读会话' : '平台单点登录' }}</span>
      <button type="button" :disabled="busy || loading" @click="refresh">核对身份</button>
      <button v-if="identity?.mode === 'sso'" type="button" :disabled="busy" @click="logout">退出编辑器</button>
      <span v-if="error" role="alert">{{ error }}</span>
    </div>
    <slot />
  </div>
  <main v-if="!identity?.authenticated" class="identity-screen">
    <section class="identity-card" aria-labelledby="identity-title" :aria-busy="loading || busy">
      <p class="identity-kicker">AW-HIL · 场景制作</p>
      <h1 id="identity-title">连接主平台资产库</h1>
      <p>从主平台登录后打开本页可自动单点登录。直接打开时也可使用主平台已有的用户编号和密码或管理员签发凭据，读取已登记的车辆、行人和交通灯模型。资产与场景仍保存在主平台。</p>
      <p v-if="loading" role="status">正在核对场景身份…</p>
      <form v-else @submit.prevent="login">
        <label for="scene-user">用户编号</label>
        <input id="scene-user" v-model="userId" name="username" autocomplete="username" required maxlength="128" :disabled="busy" placeholder="管理员已登记的用户编号" />
        <label for="scene-credential">密码或运行凭据</label>
        <input id="scene-credential" v-model="credential" name="password" type="password" autocomplete="off" required minlength="1" maxlength="128" :disabled="busy" placeholder="输入账号密码或管理员签发的运行凭据" />
        <p v-if="error" class="identity-error" role="alert">{{ error }}</p>
        <button class="identity-submit" type="submit" :disabled="busy">{{ busy ? '正在验证…' : '登录场景编辑器' }}</button>
        <button class="identity-retry" type="button" :disabled="busy" @click="refresh">重新检查受信入口</button>
      </form>
      <button class="identity-models" type="button" @click="sourceModels = true">查看车辆、行人、交通灯建模</button><p class="identity-note">可先查看带来源许可的真实网格；登记到主平台及场景点放需要登录。</p>
      <p class="identity-note">没有凭据时请联系管理员。这里不创建新账号；密码凭据不会存储，登录 token 保存在当前标签页会话中。场景会话由主平台 Redis 管理，最多有效 15 天，注销、权限撤销或到期后需重新登录。</p>
    </section>
  </main>
  <SourceModelLibrary v-if="sourceModels" read-only @close="sourceModels = false" />
</template>

<style scoped>
.identity-ready { height:100vh; padding-top:30px; box-sizing:border-box; background:#0b1120; }
.identity-toolbar { position:fixed; z-index:10000; top:0; left:0; right:0; min-height:30px; box-sizing:border-box; display:flex; gap:12px; align-items:center; padding:4px 16px; background:#111827; color:#cbd5e1; border-bottom:1px solid #334155; font:12px/1.5 system-ui; }
.identity-toolbar button { background:transparent; color:#93c5fd; border:0; cursor:pointer; }
.identity-ready :deep(.composer), .identity-ready :deep(.library) { top:30px; }
.identity-screen { position:fixed; inset:0; z-index:10001; overflow:auto; min-height:100vh; display:grid; place-items:center; background:#0b1120; color:#f8fafc; font:14px/1.7 system-ui; padding:24px; box-sizing:border-box; }
.identity-card { width:min(100%,460px); padding:36px; border:1px solid #334155; background:#111827; border-radius:10px; box-sizing:border-box; }
.identity-kicker { color:#60a5fa; letter-spacing:2px; font-size:12px; }
h1 { margin:8px 0 16px; font-size:26px; }
p { color:#94a3b8; }
form { display:flex; flex-direction:column; gap:8px; margin-top:24px; }
label { margin-top:10px; }
input { background:#0b1120; border:1px solid #475569; border-radius:5px; padding:11px 12px; color:#f8fafc; font:inherit; width:100%; box-sizing:border-box; }
input:focus { outline:2px solid #3b82f6; outline-offset:2px; }
button { font:inherit; }
.identity-submit { margin-top:16px; padding:11px; color:white; background:#2563eb; border:0; border-radius:5px; cursor:pointer; }
.identity-models { width:100%; padding:11px; margin-top:20px; border:1px solid #3b82f6; border-radius:5px; background:#162b4a; color:#bfdbfe; cursor:pointer; }
.identity-retry { background:transparent; border:0; color:#93c5fd; padding:8px; cursor:pointer; }
button:disabled { opacity:.6; cursor:wait; }
.identity-note { font-size:12px; margin-top:22px; }
.identity-error { color:#fca5a5; margin:8px 0; }
</style>
