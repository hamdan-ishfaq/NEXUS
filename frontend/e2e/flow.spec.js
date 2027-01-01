import { expect, test } from '@playwright/test'

let errors
test.beforeEach(({ page }) => {
  errors = []
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()) })
  page.on('pageerror', error => errors.push(error.message))
})
test.afterEach(() => { expect(errors).toEqual([]) })

test('start page: a sample goes through, sources show, the visitor decides', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Customers write in all day')
  await page.getByRole('button', { name: 'Charged twice' }).click()
  await expect(page.getByRole('heading', { name: 'Decided: ask a person. That is you.' })).toBeVisible()
  await page.getByRole('button', { name: /will refund the second charge/ }).click()
  await expect(page.locator('.source[data-on="true"]')).toContainText('Refund policy')
  await page.getByRole('checkbox', { name: /Refund \$49.99/ }).check()
  await page.screenshot({ path: 'test-results/start.png', fullPage: true })
  await page.getByRole('button', { name: 'Approve' }).click()
  await expect(page.getByRole('status')).toContainText('the reply is held')
  await expect(page.getByRole('status')).toContainText('done, once')

  // A refund waits for a person even when replies may go out alone.
  await page.getByRole('switch', { name: /Allow replies without a person/ }).click()
  await expect(page.getByRole('heading', { name: 'Decided: ask a person. That is you.' })).toBeVisible()
  await page.getByRole('button', { name: 'Return a lamp' }).click()
  await expect(page.getByRole('heading', { name: 'Decided: send it without a person' })).toBeVisible()

  // Nothing in the documents answers this one, so even then a person is asked.
  await page.getByRole('button', { name: 'Not in the documents' }).click()
  await expect(page.getByText('Nothing in your documents matched this message.')).toBeVisible()
  await expect(page.getByText('no source').first()).toBeVisible()
  await page.getByRole('button', { name: 'Reject' }).click()
  await expect(page.getByRole('status')).toContainText('Nothing is sent')
})

test('new workspace: the guided path from a document to its history', async ({ page }) => {
  const name = `E2E Shop ${Date.now()}`
  await page.goto('/')
  await page.getByRole('link', { name: 'Create a workspace' }).click()
  await page.getByLabel('Email').fill(`e2e-${Date.now()}@example.com`)
  await page.getByLabel('Password').fill('browser-test-password')
  await page.getByLabel('Business name').fill(name)
  await page.getByRole('button', { name: 'Create workspace' }).click()

  const tour = page.getByRole('complementary', { name: 'Guided tour' })
  await expect(tour).toContainText('Step 1 of 5')
  await tour.getByRole('button', { name: 'Show me' }).click()
  await page.getByRole('button', { name: 'Fill in a sample' }).click()
  await page.getByRole('button', { name: 'Add to knowledge base' }).click()
  await expect(page.getByText('Added. The next message can use it.')).toBeVisible()

  await expect(tour).toContainText('Step 2 of 5')
  await tour.getByRole('button', { name: 'Show me' }).click()
  await page.getByRole('button', { name: 'Use a sample message' }).click()
  await page.getByRole('button', { name: 'Process message' }).click()

  await expect(page.getByRole('heading', { name: 'Your decision' })).toBeVisible()
  await expect(page.getByRole('heading', { name: '1. Refund policy' })).toBeVisible()
  await expect(tour).toContainText('Step 4 of 5')
  await page.getByRole('button', { name: 'Edit the draft response before approving' }).click()
  await page.getByLabel('Edit draft response').fill('We have refunded the second charge.')
  await page.getByRole('button', { name: 'Save and approve' }).click()
  await expect(page.getByRole('heading', { name: 'Approved' })).toBeVisible()
  await expect(page.getByText('No reply address, so nothing will be sent.', { exact: false })).toBeVisible()

  await expect(tour).toContainText('Step 5 of 5')
  await tour.getByRole('button', { name: 'Show me' }).click()
  await page.getByRole('button', { name: /charged twice/ }).click()
  await expect(page.getByRole('region', { name: 'Timeline' })).toContainText('Edited and approved by e2e-')
  await expect(tour).toContainText('That is the whole path.')
})

test('sample data loads with one click and an approval is held while sending is off', async ({ page }) => {
  await page.goto('/#/signup')
  await page.getByLabel('Email').fill(`e2e-${Date.now()}@example.com`)
  await page.getByLabel('Password').fill('browser-test-password')
  await page.getByLabel('Business name').fill(`Sample Shop ${Date.now()}`)
  await page.getByRole('button', { name: 'Create workspace' }).click()
  await page.getByRole('button', { name: 'End tour' }).click()

  await page.getByRole('button', { name: 'Load sample data' }).click()
  await expect(page.getByText('3 replies are waiting for your decision.')).toBeVisible({ timeout: 60000 })
  await page.getByRole('button', { name: 'Approve' }).click()
  await expect(page.getByText('Approved, sending is switched off')).toBeVisible()
  await page.getByRole('button', { name: 'Next reply' }).click()
  await page.getByRole('button', { name: 'Reject' }).click()
  await expect(page.getByRole('heading', { name: 'Rejected' })).toBeVisible()
})

test('one click opens a private demo with a message being worked on', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Open the demo' }).click()
  const tour = page.getByRole('complementary', { name: 'Guided tour' })
  await expect(page.getByRole('heading', { name: 'Your decision' })).toBeVisible()
  await expect(tour).toContainText('Step 4 of 5')
  await expect(page.getByText('Charges: $49.99, $49.99.', { exact: false })).toBeVisible()
  await page.getByRole('checkbox', { name: /Refund order/ }).check()
  // For the README: the tour bar would cover the buttons in a picture of the whole page.
  await page.screenshot({ path: 'test-results/demo.png', fullPage: true, style: '[aria-label="Guided tour"] { visibility: hidden }' })
  await page.getByRole('button', { name: 'Approve reply and action' }).click()
  await expect(page.getByText('Approved, sending is switched off')).toBeVisible()
  await expect(page.getByText('Refunded $49.99 for order 4521', { exact: false })).toBeVisible({ timeout: 20000 })
  await expect(tour).toContainText('Step 5 of 5')
})

test('an assistant connects with a key, hands in a message, and cannot approve it', async ({ page, request }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Open the demo' }).click()
  await page.getByRole('button', { name: 'End tour' }).click()
  await page.getByRole('link', { name: 'Connections' }).click()
  await page.getByRole('button', { name: 'Create key' }).click()
  const settings = JSON.parse(await page.getByLabel('Paste this into the assistant').textContent()).mcpServers.nexus
  await page.screenshot({ path: 'test-results/connections.png', fullPage: true })

  const call = async (method, params) => (await (await request.post(settings.url, {
    headers: { ...settings.headers, Accept: 'application/json, text/event-stream' },
    data: { jsonrpc: '2.0', id: 1, method, params },
  })).json()).result
  const tools = (await call('tools/list', {})).tools.map(tool => tool.name)
  expect(tools.sort()).toEqual(['get_message', 'list_messages', 'search_documents', 'submit_message'])
  await call('tools/call', { name: 'submit_message', arguments: { text: 'Question from an assistant: how long is delivery?' } })

  await page.getByRole('link', { name: /Review/ }).click()
  await expect(page.getByText('Question from an assistant', { exact: false }).first()).toBeVisible({ timeout: 20000 })
})
