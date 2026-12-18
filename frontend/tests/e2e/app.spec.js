import { test, expect } from '@playwright/test'

const DEMOS = process.env.E2E_DEMO_DIR || '/tmp/demo-repos'
const PY_REPO = `${DEMOS}/hackathon-sentiment`
const TS_REPO = `${DEMOS}/shop-pricing-ts`
const GO_REPO = `${DEMOS}/textkit-go`
const JAVA_REPO = `${DEMOS}/geometry-java`
const MIXED_REPO = `${DEMOS}/mixed-stack`
const RUST_REPO = `${DEMOS}/stats-rust`
const RUBY_REPO = `${DEMOS}/pricing-ruby`
const PHP_REPO = `${DEMOS}/geometry-php`
const SITE_REPO = `${DEMOS}/landing-site`
const HASKELL_REPO = `${DEMOS}/hello-haskell`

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

async function startRun(page, repo) {
  await page.goto('/')
  await page.getByTestId('repo-url').first().fill(repo)
  await page.getByTestId('submit-repo').first().click()
  await expect(page).toHaveURL(/\/runs\/[0-9a-f-]{36}$/)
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
  await startRun(page, PY_REPO)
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
  await expect(page.getByTestId('account')).toContainText(/runs used today/)
  await expect(page.getByTestId('mcp-command')).toContainText('r2p_••••')
  await page.getByRole('button', { name: 'Show token' }).click()
  await expect(page.getByTestId('mcp-command')).toContainText(/Bearer r2p_[A-Za-z0-9_-]{20,}/)
  await noHorizontalOverflow(page)
  expect(errors).toEqual([])
})

test('TypeScript library becomes a service with its endpoints listed', async ({ page }, info) => {
  const errors = collectErrors(page)
  await startRun(page, TS_REPO)
  await expect(page.getByTestId('run-headline')).toHaveText(/Every gate passed/, { timeout: 90_000 })
  await expect(page.getByTestId('run-mode')).toHaveText(/new HTTP service/)
  await expect(page.getByTestId('endpoints')).toContainText('/run/applyDiscount')
  await expect(page.getByTestId('gates')).toContainText('Behaviour preserved')
  await expect(page.getByTestId('gates')).toContainText('Syntax check')
  await noHorizontalOverflow(page)
  await page.screenshot({ path: `test-results/screens/${info.project.name}-typescript.png`, fullPage: true })
  await page.getByRole('tab', { name: /Changes/ }).click()
  await expect(page.getByTestId('diff')).toContainText('service/server.mjs')
  expect(errors).toEqual([])
})

for (const [name, repo, file] of [
  ['Go', GO_REPO, 'cmd/service/main.go'],
  ['Java', JAVA_REPO, 'ApiServer.java'],
  ['Rust', RUST_REPO, 'src/bin/repo2prod-service.rs'],
  ['Ruby', RUBY_REPO, 'service/server.rb'],
  ['PHP', PHP_REPO, 'service/index.php'],
]) {
  test(`${name} repo reaches every gate`, async ({ page }) => {
    // The first run of a language downloads its modules into a cold cache (about 2 minutes on CI).
    test.setTimeout(300_000)
    const errors = collectErrors(page)
    await startRun(page, repo)
    await expect(page.getByTestId('run-headline')).toHaveText(/Every gate passed/, { timeout: 270_000 })
    await expect(page.getByText(name, { exact: false }).first()).toBeVisible()
    await expect(page.getByTestId('gates')).toContainText('Service boots')
    await expect(page.getByTestId('endpoints')).toContainText('/run/')
    await noHorizontalOverflow(page)
    await page.getByRole('tab', { name: /Changes/ }).click()
    await expect(page.getByTestId('diff')).toContainText(file)
    expect(errors).toEqual([])
  })
}

test('mixed repo gets one adapter per folder', async ({ page }, info) => {
  const errors = collectErrors(page)
  await startRun(page, MIXED_REPO)
  await expect(page.getByTestId('run-headline')).toHaveText(/Every gate passed/, { timeout: 120_000 })
  await expect(page.getByTestId('run-mode')).toHaveText(/2 parts/)
  const parts = page.getByTestId('parts')
  await expect(parts).toContainText('api/')
  await expect(parts).toContainText('web/')
  const gates = page.getByTestId('gates')
  await expect(gates).toContainText('api/')
  await expect(gates).toContainText('web/')
  await expect(page.getByTestId('endpoints')).toContainText('web/run/initials')
  await noHorizontalOverflow(page)
  await page.screenshot({ path: `test-results/screens/${info.project.name}-mixed.png`, fullPage: true })
  await page.getByRole('tab', { name: /PR text/ }).click()
  await expect(page.getByText('### Parts')).toBeVisible()
  expect(errors).toEqual([])
})

test('static site is packaged with nginx', async ({ page }) => {
  const errors = collectErrors(page)
  await startRun(page, SITE_REPO)
  await expect(page.getByTestId('run-headline')).toHaveText(/Every gate passed/, { timeout: 60_000 })
  await expect(page.getByTestId('run-mode')).toHaveText(/Static site/)
  await expect(page.getByTestId('gates')).toContainText('Local links resolve')
  await noHorizontalOverflow(page)
  await page.getByRole('tab', { name: /Changes/ }).click()
  await expect(page.getByTestId('diff')).toContainText('Dockerfile')
  expect(errors).toEqual([])
})

test('language without an adapter gets starter files and a report', async ({ page }) => {
  await startRun(page, HASKELL_REPO)
  await expect(page.getByTestId('run-headline')).toHaveText(/Readiness report/, { timeout: 60_000 })
  await expect(page.getByTestId('status-pill').first()).toHaveText(/Report/)
  await expect(page.getByTestId('run-mode')).toHaveText(/Readiness report and starter files/)
  await page.getByRole('tab', { name: /Changes/ }).click()
  await expect(page.getByTestId('diff')).toContainText('REPO2PROD_REPORT.md')
})

test('unknown pages show a friendly 404', async ({ page }) => {
  await page.goto('/definitely/not/here')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Nothing deployed here.')
  await page.goto('/runs/00000000-0000-0000-0000-000000000000')
  await expect(page.getByText(/does not exist/)).toBeVisible()
})
