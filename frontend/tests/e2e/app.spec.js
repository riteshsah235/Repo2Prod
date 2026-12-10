import { test, expect } from '@playwright/test'

const PY_REPO = process.env.E2E_PY_REPO || '/tmp/demo-repos/hackathon-sentiment'
const JS_REPO = process.env.E2E_JS_REPO || '/tmp/demo-repos/express-app'

async function noHorizontalOverflow(page) {
  // body clips overflow-x, so also look for any element poking past the viewport edge
  // (ignoring elements inside their own horizontal scroll containers, like code blocks).
  const offenders = await page.evaluate(() => {
    const vw = document.documentElement.clientWidth
    const scrolls = (el) => {
      for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
        const o = getComputedStyle(p).overflowX
        if (o === 'auto' || o === 'scroll' || o === 'hidden') return true
      }
      return false
    }
    return [...document.querySelectorAll('body *')]
      .filter((el) => {
        const r = el.getBoundingClientRect()
        return r.width > 0 && r.right > vw + 1 && !scrolls(el)
      })
      .slice(0, 5)
      .map((el) => `${el.tagName.toLowerCase()}.${String(el.className).slice(0, 60)} right=${Math.round(el.getBoundingClientRect().right)}`)
  })
  expect(offenders, 'nothing may stick out past the screen edge').toEqual([])
}

function collectErrors(page) {
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
  return errors
}

test('home page renders cleanly and validates input', async ({ page }, info) => {
  const errors = collectErrors(page)
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Tested service')
  await noHorizontalOverflow(page)
  await page.waitForTimeout(2200) // let the hero animation finish before the screenshot
  await page.screenshot({ path: `test-results/screens/${info.project.name}-home.png`, fullPage: true })

  await page.getByTestId('repo-url').first().fill('not a url')
  await page.getByTestId('submit-repo').first().click()
  await expect(page.getByRole('status').first()).toContainText('Paste a public GitHub repository URL')

  for (const id of ['how', 'proof', 'scorecard', 'safety', 'languages', 'faq']) {
    await expect(page.locator(`#${id}`)).toBeAttached()
  }
  const faq = page.locator('#faq details').first()
  await faq.locator('summary').click()
  await expect(faq).toHaveAttribute('open', '')
  expect(errors).toEqual([])
})

test('theme toggle switches and persists', async ({ page }) => {
  await page.goto('/')
  const before = await page.evaluate(() => getComputedStyle(document.body).backgroundColor)
  await page.getByRole('button', { name: /toggle light and dark/i }).click()
  const after = await page.evaluate(() => getComputedStyle(document.body).backgroundColor)
  expect(after).not.toBe(before)
  await page.reload()
  expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).toBe(after)
})

test('full run: messy Python repo becomes a verified service', async ({ page }, info) => {
  const errors = collectErrors(page)
  await page.goto('/')
  await page.getByTestId('repo-url').first().fill(PY_REPO)
  await page.getByTestId('submit-repo').first().click()
  await expect(page).toHaveURL(/\/runs\/[0-9a-f-]{36}$/)
  await expect(page.getByTestId('stepper')).toBeVisible()
  await expect(page.getByTestId('run-headline')).toHaveText(/Every gate passed/, { timeout: 90_000 })
  await expect(page.getByTestId('status-pill').first()).toHaveText(/Ready/)
  await expect(page.getByTestId('gates')).toContainText('Behaviour preserved')
  await expect(page.getByTestId('scorecard')).toContainText('Test coverage')
  await expect(page.getByTestId('log')).toContainText('Recorded')
  await noHorizontalOverflow(page)
  await page.screenshot({ path: `test-results/screens/${info.project.name}-run.png`, fullPage: true })

  await page.getByRole('tab', { name: /Changes/ }).click()
  const diff = page.getByTestId('diff')
  await expect(diff).toContainText('api/main.py')
  await diff.getByRole('button', { name: /api\/main\.py/ }).click()
  await expect(diff).toContainText('@app.get("/health"')
  await noHorizontalOverflow(page)
  await page.screenshot({ path: `test-results/screens/${info.project.name}-diff.png`, fullPage: true })

  await page.getByRole('tab', { name: /PR text/ }).click()
  await expect(page.getByText('Rotate these keys now')).toBeVisible()

  const download = page.waitForEvent('download')
  await page.getByRole('tab', { name: /Overview/ }).click()
  await page.getByTestId('download-zip').click()
  expect((await download).suggestedFilename()).toMatch(/repo2prod-repo\.zip$/)

  await page.getByRole('link', { name: 'My runs' }).click()
  await expect(page.getByTestId('runs')).toContainText('hackathon-sentiment')
  await noHorizontalOverflow(page)
  expect(errors).toEqual([])
})

test('unsupported language gets a readiness report', async ({ page }) => {
  await page.goto('/')
  await page.getByTestId('repo-url').first().fill(JS_REPO)
  await page.getByTestId('submit-repo').first().click()
  await expect(page.getByTestId('run-headline')).toHaveText(/Readiness report/, { timeout: 60_000 })
  await expect(page.getByTestId('status-pill').first()).toHaveText(/Report/)
})

test('unknown pages show a friendly 404', async ({ page }) => {
  await page.goto('/definitely/not/here')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Nothing deployed here.')
  await page.goto('/runs/00000000-0000-0000-0000-000000000000')
  await expect(page.getByText(/does not exist/)).toBeVisible()
})
