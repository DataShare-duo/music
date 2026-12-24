<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Bot, Copy, Download } from 'lucide-vue-next'

const guide = '/SKILL.md'
const instruction =
  '按 https://music-share.bot.cd/SKILL.md 帮我接入听见音乐，推荐 10 首适合工作时听的歌并打开播放器。'
const title = ref<HTMLHeadingElement>()
const copyField = ref<HTMLTextAreaElement>()
const feedback = ref('')

onMounted(() => title.value?.focus({ preventScroll: true }))

async function copyInstruction() {
  try {
    await navigator.clipboard.writeText(instruction)
    feedback.value = '已复制，粘贴到你的 AI 助手即可'
  } catch {
    copyField.value?.focus()
    copyField.value?.select()
    feedback.value = '已选中这句话，可手动复制'
  }
}
</script>

<template>
  <section class="agent-page" aria-labelledby="agent-title">
    <header class="agent-intro">
      <div class="agent-heading">
        <Bot :size="29" aria-hidden="true" />
        <h1 id="agent-title" ref="title" tabindex="-1">Agent 接入</h1>
      </div>
      <label for="agent-instruction">复制这句话，发给你常用的 AI 助手</label>
      <textarea id="agent-instruction" ref="copyField" :value="instruction" rows="3" readonly />
      <div class="agent-actions">
        <button class="primary" type="button" @click="copyInstruction">
          <Copy :size="16" aria-hidden="true" />复制这句话
        </button>
        <span v-if="feedback" role="status">{{ feedback }}</span>
      </div>
    </header>
    <details class="agent-downloads">
      <summary>其他接入方式</summary>
      <div class="agent-links">
        <a class="outline" :href="guide" target="_blank" rel="noopener">查看接入说明</a>
        <a class="outline" :href="guide" download="SKILL.md">
          <Download :size="16" aria-hidden="true" />下载接入文件
        </a>
        <a class="outline" href="/agents/tingjian-music.zip" download>
          <Download :size="16" aria-hidden="true" />下载 ChatGPT 插件
        </a>
      </div>
    </details>
  </section>
</template>

<style scoped>
.agent-page {
  max-width: 55rem;
}
.agent-intro {
  border: 1px solid #dce7dd;
  padding: clamp(1.1rem, 4vw, 2rem);
  border-radius: 16px;
  color: #294a37;
  background: #e7f0e7;
}
.agent-heading {
  display: flex;
  align-items: center;
  gap: 0.65rem;
}
.agent-heading svg {
  flex: none;
}
.agent-heading h1 {
  margin: 0;
}
.agent-heading h1:focus {
  outline: none;
}
.agent-intro label {
  display: block;
  margin: 1.1rem 0 0.6rem;
  color: #4f6556;
}
.agent-intro textarea {
  display: block;
  width: 100%;
  padding: 0.75rem 0.85rem;
  border: 1px solid #cdded0;
  border-radius: 8px;
  background: #fff;
  color: #294a37;
  font: inherit;
  line-height: 1.55;
  overflow-wrap: anywhere;
  resize: vertical;
}
.agent-actions,
.agent-links {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.6rem;
  margin-top: 0.85rem;
}
.agent-downloads {
  margin: 1rem 0;
  color: #4f6556;
}
.agent-downloads summary {
  width: fit-content;
  cursor: pointer;
}
.agent-actions [role='status'] {
  color: #4f6556;
}
.agent-links a,
.agent-actions button {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  text-decoration: none;
}
</style>
