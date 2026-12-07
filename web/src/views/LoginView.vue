<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { Hexagon } from 'lucide-vue-next'
import { useAuthStore } from '@/stores/auth'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Button } from '@/components/ui/button'

const { t } = useI18n()
const router = useRouter()
const auth = useAuthStore()

const username = ref('admin')
const password = ref('')
const error = ref('')
const loading = ref(false)

async function handleLogin() {
  error.value = ''
  loading.value = true
  try {
    await auth.login(username.value, password.value)
    router.push('/')
  } catch {
    error.value = t('auth.invalid')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="flex-1 flex items-center justify-center p-6 bg-[#0a0a0b]">
    <div class="w-full max-w-sm rounded-lg border border-zinc-800 bg-zinc-950 p-6 space-y-5">
      <div class="flex items-center gap-2.5">
        <div class="w-8 h-8 rounded-md bg-amber-500 text-zinc-950 flex items-center justify-center">
          <Hexagon class="w-4 h-4 stroke-[2.5]" />
        </div>
        <h1 class="text-base font-semibold tracking-tight text-zinc-100 font-mono">
          {{ t('auth.title') }}
        </h1>
      </div>

      <form class="space-y-3.5" @submit.prevent="handleLogin">
        <div class="space-y-1.5">
          <Label for="username" class="text-xs">{{ t('auth.username') }}</Label>
          <Input id="username" v-model="username" autocomplete="username" required />
        </div>
        <div class="space-y-1.5">
          <Label for="password" class="text-xs">{{ t('auth.password') }}</Label>
          <Input id="password" v-model="password" type="password" autocomplete="current-password" required />
        </div>
        <p v-if="error" class="text-xs text-destructive">{{ error }}</p>
        <Button type="submit" class="w-full" :disabled="loading">
          {{ loading ? t('common.loading') : t('auth.submit') }}
        </Button>
      </form>
    </div>
  </div>
</template>
