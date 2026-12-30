import axios from 'axios'

const api = axios.create({
  baseURL: '/api/v1',
  timeout: 180000,
})

function extractErrorMessage(err) {
  if (err?.response?.data?.detail) {
    const d = err.response.data.detail
    return typeof d === 'string' ? d : JSON.stringify(d)
  }
  return err?.message || '网络请求失败，请检查服务连接状态。'
}

export async function getSystemHealth() {
  const { data } = await api.get('/health')
  return data
}

export async function createReconstructionTask({
  files,
  description = '',
  dimensions = {},
  mode = 'full',
  enableForegroundCleanup = false,
}) {
  const form = new FormData()
  files.forEach((f, idx) => {
    form.append('images', f.blob || f, f.name || `photo_${idx}.jpg`)
  })
  form.append('description', description || '')
  form.append('dimensions_json', JSON.stringify(dimensions || {}))
  form.append('mode', mode || 'full')
  form.append('enable_foreground_cleanup', String(Boolean(enableForegroundCleanup)))

  try {
    const { data } = await api.post('/tasks', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    return data
  } catch (err) {
    throw new Error(extractErrorMessage(err))
  }
}

export async function createSampleTask(sampleKey) {
  try {
    const { data } = await api.post(`/tasks/sample/${sampleKey}`)
    return data
  } catch (err) {
    throw new Error(extractErrorMessage(err))
  }
}

export async function listTasks({ limit = 40, offset = 0, search = '', status = 'all' } = {}) {
  const { data } = await api.get('/tasks', {
    params: { limit, offset, search, status },
  })
  return data
}

export async function getTaskDetail(taskId, version = null) {
  const params = {}
  if (version !== null && version !== undefined) {
    params.version = version
  }
  const { data } = await api.get(`/tasks/${taskId}`, { params })
  return data
}

export async function cancelTask(taskId) {
  const { data } = await api.post(`/tasks/${taskId}/cancel`)
  return data
}

export async function deleteTask(taskId) {
  const { data } = await api.delete(`/tasks/${taskId}`)
  return data
}

export async function editTaskParams(taskId, baseVersion, params) {
  try {
    const { data } = await api.post(`/tasks/${taskId}/edit/params`, {
      base_version: baseVersion,
      params,
    })
    return data
  } catch (err) {
    throw new Error(extractErrorMessage(err))
  }
}

export async function editTaskNL(taskId, baseVersion, instruction) {
  try {
    const { data } = await api.post(`/tasks/${taskId}/edit/nl`, {
      base_version: baseVersion,
      instruction,
    })
    return data
  } catch (err) {
    throw new Error(extractErrorMessage(err))
  }
}

export function getExportDownloadUrl(taskId, fmt, version = null) {
  const q = version ? `?version=${encodeURIComponent(version)}` : ''
  return `/api/v1/tasks/${encodeURIComponent(taskId)}/export/${encodeURIComponent(fmt)}${q}`
}
