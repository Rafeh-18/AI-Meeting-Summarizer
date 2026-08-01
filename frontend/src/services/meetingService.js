import api from './api'

export const meetingService = {
  list: () => api.get('/meetings').then((r) => r.data.meetings),
  stats: () => api.get('/meetings/stats').then((r) => r.data.stats),
  create: (payload) => api.post('/meetings', payload).then((r) => r.data.meeting),
  remove: (id) => api.delete(`/meetings/${id}`).then((r) => r.data),
  get: (id) => api.get(`/meetings/${id}`).then((r) => r.data.meeting),
  analytics: () => api.get('/meetings/analytics').then((r) => r.data.analytics),
  upload: (formData) => api.post('/meetings/upload', formData).then((r) => r.data.meeting),
  process: (id) => api.post(`/meetings/${id}/process`).then((r) => r.data.meeting),
}