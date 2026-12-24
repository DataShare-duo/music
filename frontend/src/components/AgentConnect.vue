<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Bot, Copy, Download } from 'lucide-vue-next'

const endpoint = 'https://music-share.bot.cd/mcp'
const skill = '/skills/tingjian-music/SKILL.md'
const title = ref<HTMLHeadingElement>()
const feedback = ref('')

onMounted(() => title.value?.focus({ preventScroll: true }))

async function copyAddress() {
  try {
    await navigator.clipboard.writeText(endpoint)
    feedback.value = '已复制 MCP 地址'
  } catch {
    feedback.value = '可选中地址手动复制'
  }
}
</script>

<template>
  <section class="agent-page" aria-labelledby="agent-title">
    <header class="agent-intro">
      <Bot :size="29" aria-hidden="true" />
      <h1 id="agent-title" ref="title" tabindex="-1">Agent 接入</h1>
      <p>在 Agent 里找歌、获取推荐，用播放器或听见网页试听</p>
    </header>
    <section class="agent-panel" aria-labelledby="mcp-title">
      <h2 id="mcp-title">连接 MCP</h2>
      <p>在客户端添加远程 MCP 服务，选择 Streamable HTTP，填入以下地址</p>
      <div class="agent-endpoint">
        <code>{{ endpoint }}</code>
        <button class="primary" type="button" @click="copyAddress">
          <Copy :size="16" aria-hidden="true" />复制地址
        </button>
      </div>
      <p v-if="feedback" role="status">{{ feedback }}</p>
      <p>试试「推荐 10 首适合工作时听的歌」或「搜索星条旗永不落，打开听见播放器」</p>
    </section>
    <section class="agent-panel" aria-labelledby="skill-title">
      <h2 id="skill-title">Skill 和插件</h2>
      <p>
        使用 Skill 让 Agent 按听见的工具规则搜索、推荐和打开单曲。桌面插件包含 Skill 和 MCP 配置
      </p>
      <div class="agent-links">
        <a class="outline" :href="skill" target="_blank" rel="noopener">查看 Skill</a>
        <a class="outline" :href="skill" download="SKILL.md">
          <Download :size="16" aria-hidden="true" />下载 Skill
        </a>
        <a class="outline" href="/agents/tingjian-music.zip" download>
          <Download :size="16" aria-hidden="true" />下载 ChatGPT 插件
        </a>
      </div>
    </section>
  </section>
</template>

<style scoped>
.agent-page {
  max-width: 55rem;
}
.agent-intro,
.agent-panel {
  border: 1px solid #dce7dd;
  padding: clamp(1.1rem, 4vw, 2rem);
  border-radius: 16px;
  color: #294a37;
}
.agent-intro {
  background: #e7f0e7;
}
.agent-panel {
  margin-top: 1rem;
  background: #fff;
}
.agent-page :is(h1, h2, p) {
  margin: 0 0 0.6rem;
}
.agent-page h1:focus {
  outline: none;
}
.agent-page p {
  color: #4f6556;
  line-height: 1.65;
}
.agent-page p:last-child {
  margin-bottom: 0;
}
.agent-endpoint,
.agent-links {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.6rem;
  margin: 0.9rem 0;
}
.agent-endpoint code {
  flex: 1 1 14rem;
  background: #f2f6f1;
  border-radius: 8px;
  padding: 0.65rem;
  overflow-wrap: anywhere;
}
.agent-links a,
.agent-endpoint button {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  text-decoration: none;
}
</style>
