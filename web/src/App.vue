<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { BarChart3, BookOpen, Cpu, Hexagon, LogOut } from 'lucide-vue-next'
import { useAuthStore } from '@/stores/auth'

const { t, locale } = useI18n()
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const showNav = computed(() => route.name !== 'login' && (auth.authenticated || !auth.authRequired))

const navItems = computed(() => [
  { to: '/', label: t('nav.workspaces'), icon: Hexagon, active: route.path === '/' || route.path.startsWith('/workspaces') },
  { to: '/devices', label: t('nav.devices'), icon: Cpu, active: route.path.startsWith('/devices') },
  { to: '/skills', label: t('nav.skills'), icon: BookOpen, active: route.path.startsWith('/skills') },
  { to: '/usage', label: t('nav.usage'), icon: BarChart3, active: route.path.startsWith('/usage') },
])

function toggleLocale() {
  setLocaleValue(locale.value === 'zh-CN' ? 'en-US' : 'zh-CN')
}

import { setLocale as setLocaleValue } from '@/i18n'

function handleLogout() {
  auth.logout()
  router.push('/login')
}
</script>

<template>
  <div class="min-h-screen flex flex-col bg-background text-foreground">
    <header
      v-if="showNav"
      class="h-12 border-b border-zinc-800/90 bg-zinc-950/95 backdrop-blur px-4 flex items-center justify-between sticky top-0 z-30"
    >
      <div class="flex items-center gap-6">
        <router-link to="/" class="flex items-center gap-2 font-semibold tracking-tight text-sm text-zinc-100">
          <span class="w-6 h-6 rounded-md bg-amber-500 text-zinc-950 flex items-center justify-center">
            <Hexagon class="w-3.5 h-3.5 stroke-[2.5]" />
          </span>
          <span class="font-mono tracking-tight">{{ t('app.name') }}</span>
        </router-link>

        <nav class="flex items-center gap-1">
          <router-link
            v-for="item in navItems"
            :key="item.to"
            :to="item.to"
            class="px-2.5 py-1.5 rounded-md text-xs font-medium flex items-center gap-1.5 transition-colors duration-150"
            :class="
              item.active
                ? 'bg-zinc-800/90 text-amber-400'
                : 'text-zinc-400 hover:text-zinc-100 hover:bg-zinc-900'
            "
          >
            <component :is="item.icon" class="w-3.5 h-3.5" />
            <span>{{ item.label }}</span>
          </router-link>
        </nav>
      </div>

      <div class="flex items-center gap-1.5">
        <span
          v-if="auth.mode === 'local_bypass'"
          class="text-[11px] font-mono px-2 py-0.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-400"
        >
          {{ t('nav.localBypass') }}
        </span>
        <button
          type="button"
          class="px-2 py-1 rounded-md text-xs font-mono text-zinc-400 hover:text-zinc-100 hover:bg-zinc-900 transition-colors"
          @click="toggleLocale"
        >
          {{ locale === 'zh-CN' ? 'EN' : '中文' }}
        </button>
        <button
          v-if="auth.authRequired && auth.authenticated"
          type="button"
          :title="t('nav.logout')"
          class="px-2 py-1 rounded-md text-xs text-zinc-400 hover:text-zinc-100 hover:bg-zinc-900 transition-colors flex items-center gap-1"
          @click="handleLogout"
        >
          <LogOut class="w-3.5 h-3.5" />
          <span class="hidden sm:inline">{{ t('nav.logout') }}</span>
        </button>
      </div>
    </header>

    <main class="flex-1 flex flex-col">
      <router-view />
    </main>
  </div>
</template>
