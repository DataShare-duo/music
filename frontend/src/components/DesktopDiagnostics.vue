<script setup lang="ts">
import { ref } from 'vue'
import { Activity, ArrowLeft, Database, UserRound } from 'lucide-vue-next'
import { api, time } from '../api'
import { usePersonal } from '../stores/personal'
import { usePlayer } from '../stores/player'

const emit = defineEmits<{ back: [] }>()
const player = usePlayer()
const personal = usePersonal()
const service = ref('等待检查')
const profile = ref('等待检查')
const checking = ref(false)

async function checkService() {
  checking.value = true
  try {
    const result = await api<{ status: string; database: string }>('/health')
    service.value =
      result.status === 'ok' && result.database === 'ok'
        ? '本机服务与数据库连接正常'
        : '服务连接异常'
  } catch (error) {
    service.value = (error as Error).message
  } finally {
    checking.value = false
  }
}

async function checkProfile() {
  await personal.load()
  profile.value =
    personal.error || (personal.active ? '本机个人空间已启用' : '本机个人空间尚未启用')
}
</script>

<template>
  <section class="desktop-diagnostics" aria-label="服务检查与播放事件">
    <header>
      <button class="outline" @click="emit('back')"><ArrowLeft :size="16" />返回个人空间</button>
      <h1>服务检查与播放事件</h1>
    </header>
    <div class="diagnostic-cards">
      <section>
        <h2><Database :size="19" />本机音乐服务</h2>
        <p role="status">{{ service }}</p>
        <button class="outline" :disabled="checking" @click="checkService">检查连接</button>
      </section>
      <section>
        <h2><UserRound :size="19" />本机个人空间</h2>
        <p role="status">{{ profile }}</p>
        <button class="outline" :disabled="personal.busy" @click="checkProfile">
          检查个人空间
        </button>
      </section>
      <section>
        <h2><Activity :size="19" />播放状态</h2>
        <p>{{ player.current?.title || '尚未播放' }}</p>
        <p>
          {{ player.session?.play_source_name || '—' }} · {{ time(player.position) }} /
          {{ time(player.duration) }}
        </p>
        <p>{{ player.playing ? '播放中' : player.message || '未播放' }}</p>
        <button
          class="outline"
          :disabled="!player.current && !player.resumeContinuation"
          @click="player.toggle()"
        >
          {{ player.playing || player.continuing ? '暂停' : '继续播放' }}
        </button>
      </section>
    </div>
    <h2>事件记录</h2>
    <p v-if="!player.events.length">暂无播放事件</p>
    <ul v-else>
      <li v-for="(event, index) in player.events" :key="index">
        <time>{{ new Date(event.at).toLocaleTimeString() }}</time
        ><span>{{ event.text }}</span>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.desktop-diagnostics h1 {
  font-size: clamp(24px, 4vw, 34px);
}
.desktop-diagnostics h2 {
  font-size: 18px;
}
.diagnostic-cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 12px;
  margin-block: 20px;
}
.diagnostic-cards section {
  padding: 16px;
  border: 1px solid #dbe7df;
  background: #f5faf7;
  border-radius: 13px;
}
.diagnostic-cards h2 {
  display: flex;
  gap: 8px;
  align-items: center;
  margin: 0;
}
.desktop-diagnostics ul {
  list-style: none;
  padding: 0;
}
.desktop-diagnostics li {
  display: flex;
  gap: 16px;
  align-items: baseline;
  border-bottom: 1px solid #dfe8e2;
  padding: 8px 0;
}
.desktop-diagnostics time {
  color: #50695e;
  font-variant-numeric: tabular-nums;
}
</style>
