<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Bot, Copy } from 'lucide-vue-next'

const instruction =
  '我想试试听见音乐，请按 https://music-share.bot.cd/SKILL.md 帮我接入，接好后用「推荐歌曲」找最多 10 首适合工作时听、能播放的歌，把播放器直接显示在这段对话里'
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
    <header class="agent-heading">
      <Bot :size="26" :stroke-width="1.75" aria-hidden="true" />
      <h1 id="agent-title" ref="title" tabindex="-1">Agent 接入</h1>
    </header>
    <label for="agent-instruction">复制这句话，发给你常用的 AI 助手</label>
    <textarea id="agent-instruction" ref="copyField" :value="instruction" rows="4" readonly />
    <div class="agent-actions">
      <button class="primary agent-copy" type="button" @click="copyInstruction">
        <Copy :size="17" aria-hidden="true" />复制这句话
      </button>
      <span role="status">{{ feedback }}</span>
    </div>
  </section>
</template>

<style scoped>
.agent-page {
  position: relative;
  isolation: isolate;
  overflow: hidden;
  max-width: 49rem;
  margin-inline: auto;
  padding: clamp(1.125rem, 4.6vw, 2.5rem);
  border: 1px solid #dce7dd;
  border-radius: 1.375rem;
  color: #223f32;
  background: linear-gradient(140deg, #f3f8f2 12%, #e6f0e7);
  box-shadow: 0 12px 32px #294a3710;
}
.agent-page::before {
  content: '';
  position: absolute;
  z-index: -1;
  inset: -9rem -4rem auto auto;
  width: 18rem;
  aspect-ratio: 1;
  border-radius: 50%;
  background: repeating-radial-gradient(circle, transparent 0 18px, #37755919 18px 19px);
  pointer-events: none;
}
.agent-heading {
  display: flex;
  align-items: center;
  gap: 0.875rem;
}
.agent-heading svg {
  flex: none;
  width: 3.25rem;
  height: 3.25rem;
  padding: 0.8125rem;
  border-radius: 0.95rem;
  color: #fff;
  background: linear-gradient(145deg, #437b60, var(--green));
  box-shadow: 0 4px 12px #28624e28;
}
.agent-heading h1 {
  margin: 0;
  font-size: clamp(1.625rem, 4vw, 2.25rem);
  font-weight: 750;
  line-height: 1.2;
}
.agent-heading h1:focus {
  outline: none;
}
.agent-page label {
  display: block;
  margin: clamp(1.25rem, 3vw, 1.75rem) 0 0.75rem;
  color: #405d4e;
  font-size: 0.9375rem;
  line-height: 1.5;
}
.agent-page textarea {
  display: block;
  width: 100%;
  min-height: calc(2lh + 1.875rem);
  padding: 0.9375rem 1rem;
  border: 1px solid #cbded1;
  border-inline-start: 3px solid #87ac96;
  border-radius: 0.75rem;
  background: #fcfefc;
  color: inherit;
  field-sizing: content;
  font: inherit;
  font-size: clamp(0.9375rem, 2.4vw, 1.0625rem);
  line-height: 1.65;
  overflow-wrap: anywhere;
  resize: none;
}
.agent-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.75rem 1rem;
  margin-top: 1.125rem;
}
.agent-copy {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 0.55rem;
  min-height: 2.875rem;
  padding: 0.7rem 1.125rem;
  border-radius: 0.7rem;
  font-size: 0.9375rem;
  font-weight: 650;
  box-shadow: 0 4px 10px #28624e24;
}
.agent-copy:hover {
  background: #204f3e;
}
.agent-copy:focus-visible,
.agent-page textarea:focus-visible {
  outline: 2px solid var(--green);
  outline-offset: 3px;
}
.agent-actions [role='status'] {
  color: #405d4e;
  font-size: 0.875rem;
}
.agent-actions [role='status']:empty {
  position: absolute;
}
@media (max-width: 580px) {
  .agent-page::before {
    right: -8rem;
  }
  .agent-actions {
    justify-content: center;
  }
  .agent-copy {
    width: 100%;
  }
}
</style>
