import { apiFetch } from './api'
import { SAMPLE_DOCS, SAMPLE_MESSAGES } from './sampleData'

async function post(path, body) {
  const res = await apiFetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  if (res.ok) return
  const detail = (await res.json().catch(() => ({}))).detail
  throw new Error(typeof detail === 'string' ? detail : `The server answered ${res.status}.`)
}

// Two invented documents and up to three invented messages, through the ordinary routes.
export async function loadSamples(businessId, messages = SAMPLE_MESSAGES.length) {
  for (const doc of SAMPLE_DOCS) await post(`/api/businesses/${businessId}/kb`, doc)
  for (const [i, message] of SAMPLE_MESSAGES.slice(0, messages).entries()) {
    await post('/api/items', {
      business_id: businessId, original_text: message,
      sender_email: `sample.customer${i + 1}@example.com`,
      source_ref: `sample-${businessId}-${i}`, // pressing twice does not add them twice
    })
  }
}
