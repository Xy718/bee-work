<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { Boxes, Cpu, BookOpen, BarChart3, LogOut, ShieldCheck, Globe } from 'lucide-vue-next'
import { useAuthStore } from '@/stores/auth'
import { setLocale } from '@/i18n'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'

const { t, locale } = useI18n()
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const showNav = computed(() => route.name !== 'login' && (auth.authenticated || !auth.authRequired))

function toggleLocale() {
  setLocale(locale.value === 'zh-CN' ? 'en-US' : 'zh-CN')
}

function handleLogout() {
  auth.logout()
  router.push('/login')
}
</script>

<template>
  <div class="min-h-screen flex flex-col bg-background text-foreground">
    <header
      v-if="showNav"
      class="h-14 border-b border-border bg-card/80 backdrop-blur px-4 flex items-center justify-between sticky top-0 z-30"
    >
      <div class="flex items-center gap-6">
        <router-link to="/" class="flex items-center gap-2 font-semibold tracking-tight text-base">
          <span class="w-7 h-7 rounded-lg bg-primary text-primary-foreground flex items-center justify-center text-xs font-bold">
            BW
          </span>
          <span>{{ t('app.name') }}</span>
        </router-link>

        <nav class="hidden md:flex items-center gap-1">
          <Button variant="ghost" size="sm" as-child>
            <router-link to="/" class="flex items-center gap-1.5">
              <Boxes class="w-4 h-4" />
              {{ t('nav.workspaces') }}
            </router-link>
          </Button>
          <Button variant="ghost" size="sm" as-child>
            <router-link to="/devices" class="flex items-center gap-1.5">
              <Cpu class="w-4 h-4" />
              {{ t('nav.devices') }}
            </router-link>
          </Button>
          <Button variant="ghost" size="sm" as-child>
            <router-link to="/skills" class="flex items-center gap-1.5">
              <BookOpen class="w-4 h-4" />
              {{ t('nav.skills') }}
            </router-link>
          </Button>
          <Button variant="ghost" size="sm" as-child>
            <router-link to="/usage" class="flex items-center gap-1.5">
              <BarChart3 class="w-4 h-4" />
              {{ t('nav.usage') }}
            </router-link>
          </Button>
        </nav>
      </div>

      <div class="flex items-center gap-2">
        <Badge v-if="auth.mode === 'local_bypass'" variant="secondary" class="gap-1">
          <ShieldCheck class="w-3.5 h-3.5" />
          {{ t('nav.localBypass') }}
        </Badge>
        <Button variant="ghost" size="sm" @click="toggleLocale" class="gap-1.5">
          <Globe class="w-4 h-4" />
          <span>{{ locale === 'zh-CN' ? '中文' : 'EN' }}</span>
        </Button>
        <Button
          v-if="auth.authRequired && auth.authenticated"
          variant="ghost"
          size="sm"
          @click="handleLogout"
          class="gap-1.5"
        >
          <LogOut class="w-4 h-4" />
          <span>{{ t('nav.logout') }}</span>
        </Button>
      </div>
    </header>

    <main class="flex-1 flex flex-col">
      <router-view />
    </main>
  </div>
</template>
