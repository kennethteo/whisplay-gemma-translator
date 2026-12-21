/**
 * Copyright 2026 Google LLC
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

// Client for the calendar assistant routes in backend/server.py, plus the
// chunked TTS player (moved from the translator) used to speak replies.

import { splitTextIntoSpeechChunks } from "./api"

async function getJson(url, options = {}) {
  const response = await fetch(url, { cache: "no-store", ...options })
  if (!response.ok) throw new Error(`${url} failed: ${response.status}`)
  return response.json()
}

const postJson = (url, body) =>
  getJson(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  })

export const fetchAgenda = () => getJson("/api/calendar/agenda")

export const askCalendar = (text) => postJson("/api/calendar/ask", { text })

export async function fetchReminders() {
  const data = await getJson("/api/reminders")
  return data.pending || []
}

export const dismissReminders = (ids) => postJson("/api/reminders/dismiss", { ids })

// Speaks text through /api/tts (English). Chunks are synthesized in parallel
// and played in order. Calling speak() or stop() cancels earlier speech.
export function createSpeaker() {
  let session = null
  let player = null

  const stop = () => {
    if (session) {
      session.cancelled = true
      session.controllers.forEach((controller) => controller.abort())
      session = null
    }
    if (player) {
      player.pause()
      player.onended?.()
      player = null
    }
  }

  const playBlob = (blob, current) =>
    new Promise((resolve, reject) => {
      if (current.cancelled) return resolve()
      const objectUrl = URL.createObjectURL(blob)
      const audio = new Audio(objectUrl)
      player = audio
      const finish = () => {
        URL.revokeObjectURL(objectUrl)
        if (player === audio) player = null
        resolve()
      }
      audio.onended = finish
      audio.onerror = () => {
        finish()
        reject(new Error("TTS playback failed"))
      }
      audio.play().catch((err) => {
        finish()
        reject(err)
      })
    })

  const speak = async (text) => {
    stop()
    const current = { cancelled: false, controllers: new Set() }
    session = current
    const syntheses = splitTextIntoSpeechChunks(text).map((chunk) => {
      const controller = new AbortController()
      current.controllers.add(controller)
      return fetch(`/api/tts?text=${encodeURIComponent(chunk)}&lang=en`, {
        cache: "no-store",
        signal: controller.signal,
      }).then((response) => {
        if (!response.ok) throw new Error(`TTS failed: ${response.status}`)
        return response.blob()
      })
    })
    try {
      for (const synthesis of syntheses) {
        const blob = await synthesis
        if (current.cancelled) return
        await playBlob(blob, current)
      }
    } catch (err) {
      if (!current.cancelled) throw err
    } finally {
      if (session === current) session = null
    }
  }

  return { speak, stop }
}
