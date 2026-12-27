<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { ApiError, getApi, postApi } from '../shared/api';
import { AuthCard } from '../shared/components';

// AuthCard keeps the shared UiButton/UiTextField/UiFeedback auth contract;
// its native fields follow the reference login surface for reliable text.

const csrfToken = ref('');
const error = ref('');
const initializing = ref(false);
const loading = ref(false);

async function initialize(): Promise<void> {
  if (initializing.value || loading.value) return;
  initializing.value = true;
  error.value = '';
  try {
    const { data } = await getApi<{ csrf_token: string }>('/auth/csrf');
    csrfToken.value = data?.csrf_token || '';
    if (!csrfToken.value) error.value = '未能建立安全会话，请重试。';
  } catch {
    error.value = '无法建立安全会话，请检查网络后重试。';
  } finally {
    initializing.value = false;
  }
}

onMounted(() => {
  document.title = '登录 · Emby Apex';
  void initialize();
});

async function submit(credentials: { username: string; password: string; password2: string }): Promise<void> {
  if (initializing.value || loading.value || !csrfToken.value) return;
  loading.value = true;
  error.value = '';
  try {
    await postApi('/auth/login', { username: credentials.username, password: credentials.password }, csrfToken.value);
    window.location.assign('/dashboard');
  } catch (reason) {
    if (reason instanceof ApiError && reason.status === 400 && /csrf/i.test(reason.message)) {
      csrfToken.value = '';
      error.value = '安全会话已失效，请重新建立会话后登录。';
    } else {
      error.value = reason instanceof ApiError ? reason.message : '登录失败，请检查网络后重试。';
    }
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <AuthCard
    title="管理员登录" subtitle="使用 APEX 管理账号继续" brand-caption="媒体服务运营台"
    username-label="管理员账号" submit-label="登录" loading-label="登录中"
    :error="error" :loading="loading" :initializing="initializing"
    :retry-session="!initializing && !csrfToken" @retry="initialize" @submit="submit"
  />
</template>
