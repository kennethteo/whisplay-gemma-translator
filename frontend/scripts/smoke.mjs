// UI smoke test for the calendar assistant kiosk.
// Serves the production build with `vite preview`, mocks every backend route,
// and drives push-to-talk and the reminder banner in headless Chromium.
// Usage: npm run build && npm run smoke

import { spawn } from "node:child_process"
import { createRequire } from "node:module"

const require = createRequire(import.meta.url)
const { chromium } = require("playwright")

const PORT = 4173
const BASE = `http://localhost:${PORT}`

function silentWav(seconds = 0.1, rate = 16000) {
  const samples = Math.round(seconds * rate)
  const buf = Buffer.alloc(44 + samples * 2)
  buf.write("RIFF", 0)
  buf.writeUInt32LE(36 + samples * 2, 4)
  buf.write("WAVE", 8)
  buf.write("fmt ", 12)
  buf.writeUInt32LE(16, 16)
  buf.writeUInt16LE(1, 20)
  buf.writeUInt16LE(1, 22)
  buf.writeUInt32LE(rate, 24)
  buf.writeUInt32LE(rate * 2, 28)
  buf.writeUInt16LE(2, 32)
  buf.writeUInt16LE(16, 34)
  buf.write("data", 36)
  buf.writeUInt32LE(samples * 2, 40)
  return buf
}

async function waitForServer(url, timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    try {
      const res = await fetch(url)
      if (res.ok) return
    } catch {
      // not up yet
    }
    await new Promise((r) => setTimeout(r, 200))
  }
  throw new Error(`preview server did not start at ${url}`)
}

function assert(condition, message) {
  if (!condition) throw new Error(message)
}

const soon = (minutes) => new Date(Date.now() + minutes * 60000).toISOString()

async function run() {
  const state = {
    sttCalls: 0,
    askCalls: [],
    dismissCalls: [],
    reminderOn: false,
    dismissed: false,
  }
  const wav = silentWav()

  const browser = await chromium.launch({
    args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--autoplay-policy=no-user-gesture-required"],
  })
  const context = await browser.newContext({ viewport: { width: 480, height: 320 } })
  await context.grantPermissions(["microphone"], { origin: BASE })
  const page = await context.newPage()
  // Slow the microphone down to Pi-like startup time so quick taps race it.
  await page.addInitScript(() => {
    const original = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices)
    navigator.mediaDevices.getUserMedia = (constraints) =>
      new Promise((resolve) => setTimeout(resolve, 300)).then(() => original(constraints))
  })
  page.on("pageerror", (err) => console.error("[pageerror]", err.message))

  const json = (route, body) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) })

  await page.route("**/api/calendar/agenda", (route) =>
    json(route, {
      authorized: true,
      online: true,
      lastSync: new Date().toISOString(),
      next: { id: "s", title: "Standup", start: soon(25), end: soon(55), allDay: false, time: "10:30 AM" },
      today: [
        { id: "s", title: "Standup", start: soon(25), end: soon(55), allDay: false, time: "10:30 AM" },
        { id: "g", title: "Gym", start: soon(300), end: soon(360), allDay: false, time: "6 PM" },
      ],
    }),
  )
  await page.route("**/api/stt", (route) => {
    state.sttCalls += 1
    return json(route, { text: "what's on tomorrow" })
  })
  await page.route("**/api/calendar/ask", (route) => {
    state.askCalls.push(route.request().postDataJSON())
    return json(route, { reply: "Nothing on your calendar tomorrow.", events: [], created: null })
  })
  await page.route("**/api/tts*", (route) =>
    route.fulfill({ status: 200, contentType: "audio/wav", body: wav }),
  )
  await page.route("**/api/reminders", (route) =>
    json(route, {
      pending:
        state.reminderOn && !state.dismissed
          ? [{ id: "r1", title: "Dentist", start: soon(10), spoken: "Reminder: Dentist at 3 PM." }]
          : [],
    }),
  )
  await page.route("**/api/reminders/dismiss", (route) => {
    state.dismissCalls.push(route.request().postDataJSON())
    state.dismissed = true
    return json(route, { status: "ok" })
  })
  await page.route("**/api/hardware", (route) => json(route, { enabled: false }))

  await page.goto(BASE)

  // (a) agenda renders
  await page.getByText("Standup").first().waitFor({ timeout: 5000 })

  // (b) push-to-talk: hold Z, release, see the reply
  await page.keyboard.down("z")
  await page.waitForTimeout(800)
  await page.keyboard.up("z")
  await page.getByText("Nothing on your calendar tomorrow.").waitFor({ timeout: 8000 })
  assert(state.sttCalls === 1, `expected 1 STT call, got ${state.sttCalls}`)
  assert(state.askCalls[0]?.text === "what's on tomorrow", "ask was not sent the transcript")

  // (b2) a quick tap released before the mic opens must not leave it stuck listening
  await page.keyboard.down("z")
  await page.waitForTimeout(100)
  await page.keyboard.up("z")
  await page.waitForTimeout(1000)
  const tapPanel = await page.locator(".assistant-panel").getAttribute("class")
  assert(!tapPanel.includes("listening"), `quick tap left the panel stuck: ${tapPanel}`)
  await page.keyboard.down("z")
  await page.waitForTimeout(800)
  await page.keyboard.up("z")
  await page.waitForTimeout(1500)
  assert(state.sttCalls === 2, `press after a quick tap did not record (STT calls: ${state.sttCalls})`)

  // (c) reminder banner appears
  state.reminderOn = true
  await page.locator(".reminder-banner").getByText("Dentist").waitFor({ timeout: 12000 })

  // (d) Z dismisses the reminder instead of recording
  await page.keyboard.down("z")
  await page.waitForTimeout(400)
  await page.keyboard.up("z")
  await page.locator(".reminder-banner").waitFor({ state: "detached", timeout: 3000 })
  assert(state.dismissCalls.length === 1, `expected 1 dismiss call, got ${state.dismissCalls.length}`)
  assert(
    JSON.stringify(state.dismissCalls[0]?.ids) === JSON.stringify(["r1"]),
    `dismiss ids were ${JSON.stringify(state.dismissCalls[0])}`,
  )
  await page.waitForTimeout(1000)
  assert(state.sttCalls === 2, `dismiss press started a recording (STT calls: ${state.sttCalls})`)

  // (e) no horizontal overflow at 480x320, nor at 320x480
  for (const viewport of [{ width: 480, height: 320 }, { width: 320, height: 480 }]) {
    await page.setViewportSize(viewport)
    await page.waitForTimeout(200)
    const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth)
    assert(scrollWidth <= viewport.width, `horizontal overflow at ${viewport.width}x${viewport.height}: ${scrollWidth}`)
  }

  if (process.env.SMOKE_SCREENSHOT) {
    await page.setViewportSize({ width: 480, height: 320 })
    await page.screenshot({ path: process.env.SMOKE_SCREENSHOT })
  }

  await browser.close()
}

const preview = spawn("npx", ["vite", "preview", "--port", String(PORT), "--strictPort"], {
  stdio: "ignore",
  detached: true,
})

let exitCode = 0
try {
  await waitForServer(BASE)
  await run()
  console.log("SMOKE OK")
} catch (err) {
  console.error("SMOKE FAILED:", err.message)
  exitCode = 1
} finally {
  try {
    process.kill(-preview.pid)
  } catch {
    // already gone
  }
}
process.exit(exitCode)
