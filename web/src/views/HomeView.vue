<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'

const { t } = useI18n()
</script>

<template>
  <div class="max-w-6xl mx-auto w-full p-6">
    <Card>
      <CardHeader>
        <CardTitle>{{ t('nav.workspaces') }}</CardTitle>
      </CardHeader>
      <CardContent class="text-sm text-muted-foreground">
        {{ t('app.subtitle') }}
      </CardContent>
    </Card>
  </div>
</template>
