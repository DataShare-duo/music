<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Download, Monitor, Smartphone, TabletSmartphone } from 'lucide-vue-next'

const release = 'https://github.com/DataShare-duo/music/releases/download/v0.2.2'
const clients = [
  {
    title: 'Windows 桌面端',
    icon: Monitor,
    version: 'v0.2.2',
    system: 'Windows 11 x64',
    detail: '需要安装 Microsoft Edge WebView2 Runtime',
    file: 'Tingjian-Windows-x64-v0.2.2.exe',
    format: 'EXE',
    size: '79.3 MiB',
  },
  {
    title: '安卓端',
    icon: Smartphone,
    version: 'v1.0.2',
    system: 'Android 8.0 及以上',
    detail: '已签名测试包，也适用于支持 APK 的华为设备',
    file: 'Tingjian-Android-v1.0.2-test.apk',
    format: 'APK',
    size: '约 13 MiB',
  },
  {
    title: '鸿蒙端',
    icon: TabletSmartphone,
    version: 'v1.0.2',
    system: 'HarmonyOS 5 / 6',
    detail: '测试包需在 DevEco Studio 为测试设备签名后安装',
    file: 'Tingjian-HarmonyOS-v1.0.2-unsigned.hap',
    format: 'HAP',
    size: '318 KiB',
  },
]

const title = ref<HTMLHeadingElement>()
onMounted(() => title.value?.focus({ preventScroll: true }))
</script>

<template>
  <section class="client-downloads" aria-labelledby="client-downloads-title">
    <header class="download-intro">
      <h1 id="client-downloads-title" ref="title" tabindex="-1">客户端下载</h1>
      <p>客户端与网页版共用账号，收藏、喜欢和播放历史可跨设备同步</p>
    </header>
    <ul class="download-list">
      <li v-for="client in clients" :key="client.file" class="download-card">
        <div class="platform-heading">
          <span class="platform-icon">
            <component :is="client.icon" :size="25" aria-hidden="true" />
          </span>
          <div>
            <h2>{{ client.title }}</h2>
            <span class="client-version">{{ client.version }}</span>
          </div>
        </div>
        <p class="client-system">{{ client.system }}</p>
        <p class="client-detail">{{ client.detail }}</p>
        <a
          class="primary download-action"
          :href="`${release}/${client.file}`"
          :aria-label="`下载${client.title} ${client.format}`"
        >
          <Download :size="17" aria-hidden="true" />下载 {{ client.format }}
          <span>{{ client.size }}</span>
        </a>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.download-intro {
  padding: clamp(1.25rem, 4vw, 2.6rem);
  border: 1px solid #dce7dd;
  border-radius: 16px;
  background: linear-gradient(115deg, #e8f1e9, #f3f6ee);
}
.download-intro h1 {
  margin: 0 0 0.55rem;
  color: #294a37;
  font-size: clamp(1.6rem, 4vw, 2.25rem);
  line-height: 1.25;
}
.download-intro h1:focus {
  outline: none;
}
.download-intro p {
  margin: 0;
  color: #4f6556;
  font-size: 0.9rem;
  line-height: 1.65;
}
.download-list {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 14rem), 1fr));
  gap: 1rem;
  margin: 1rem 0 0;
  padding: 0;
  list-style: none;
}
.download-card {
  display: flex;
  flex-direction: column;
  padding: clamp(1rem, 2.25vw, 1.5rem);
  border: 1px solid #e0e8e1;
  border-radius: 14px;
  background: #fff;
}
.platform-heading {
  display: flex;
  align-items: center;
  gap: 0.8rem;
}
.platform-icon {
  flex: 0 0 auto;
  display: grid;
  place-items: center;
  width: 3rem;
  height: 3rem;
  border-radius: 12px;
  background: #eaf4ee;
  color: var(--green);
}
.platform-heading h2 {
  margin: 0 0 0.2rem;
  color: #294136;
  font-size: 1.06rem;
  line-height: 1.3;
}
.client-version,
.client-detail {
  color: #52675a;
  font-size: 0.83rem;
}
.client-system {
  margin: 1.15rem 0 0.28rem;
  color: #344c40;
  font-size: 0.91rem;
  font-weight: 600;
}
.client-detail {
  margin: 0 0 1.25rem;
  line-height: 1.65;
}
.download-action {
  display: flex;
  align-items: center;
  min-height: 2.75rem;
  margin-top: auto;
  color: #fff;
  font-size: 0.85rem;
  font-weight: 600;
}
.download-action:hover {
  background: #1e5140;
}
.download-action span {
  margin-left: auto;
  color: #e6f1eb;
  font-size: 0.75rem;
  font-weight: 400;
  white-space: nowrap;
}
</style>
