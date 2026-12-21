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

import React, { useCallback, useEffect, useRef, useState } from "react"
import AgendaView from "./components/AgendaView"
import ReminderBanner from "./components/ReminderBanner"
import { useAudioRecorder } from "./hooks/useAudioRecorder"
import { transcribeAudio } from "./utils/api"
import { playBlip } from "./utils/audio-blip"
import {
  askCalendar,
  createSpeaker,
  dismissReminders,
  fetchAgenda,
  fetchReminders,
} from "./utils/calendarApi"

// Calendar assistant kiosk.
// Hold Z or the Whisplay button → record → /api/stt (en) → /api/calendar/ask
// → show and speak the reply. Reminders from /api/reminders take over the
// screen; the next press dismisses them instead of recording.

const AGENDA_POLL_MS = 30000
const REMINDER_POLL_MS = 10000
const CLOCK_TICK_MS = 15000
const REPEAT_REMINDER_MS = 120000

function CalendarApp() {
  const [agenda, setAgenda] = useState(null)
  const [now, setNow] = useState(() => new Date())
  const [phase, setPhase] = useState("idle") // idle | listening | thinking | speaking
  const [transcript, setTranscript] = useState("")
  const [reply, setReply] = useState("")
  const [activeReminders, setActiveReminders] = useState([])
  const [reminderQueue, setReminderQueue] = useState([])

  const speakerRef = useRef(null)
  if (!speakerRef.current) speakerRef.current = createSpeaker()
  const seenReminderIdsRef = useRef(new Set())
  const repeatTimerRef = useRef(null)
  const pressConsumedRef = useRef(false)
  // The mic can take a moment to open; a release during that wait is remembered.
  const startingRef = useRef(false)
  const releasedWhileStartingRef = useRef(false)
  const phaseRef = useRef(phase)
  const activeRemindersRef = useRef(activeReminders)
  phaseRef.current = phase
  activeRemindersRef.current = activeReminders

  const { startRecording, stopRecording, micError } = useAudioRecorder()

  const refreshAgenda = useCallback(async () => {
    try {
      setAgenda(await fetchAgenda())
    } catch (err) {
      console.debug("Agenda unavailable:", err)
    }
  }, [])

  useEffect(() => {
    refreshAgenda()
    const id = window.setInterval(refreshAgenda, AGENDA_POLL_MS)
    return () => window.clearInterval(id)
  }, [refreshAgenda])

  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), CLOCK_TICK_MS)
    return () => window.clearInterval(id)
  }, [])

  useEffect(() => {
    if (micError) setReply(`Microphone unavailable: ${micError}`)
  }, [micError])

  useEffect(() => {
    const preventContextMenu = (e) => e.preventDefault()
    window.addEventListener("contextmenu", preventContextMenu)
    return () => window.removeEventListener("contextmenu", preventContextMenu)
  }, [])

  const speak = useCallback(async (text) => {
    setPhase("speaking")
    try {
      await speakerRef.current.speak(text)
    } catch (err) {
      console.error(err)
    } finally {
      if (phaseRef.current === "speaking") setPhase("idle")
    }
  }, [])

  // Poll for reminders; queue ones not shown before.
  useEffect(() => {
    let cancelled = false
    const poll = async () => {
      try {
        const pending = await fetchReminders()
        const fresh = pending.filter((r) => !seenReminderIdsRef.current.has(`${r.id}@${r.start}`))
        if (!cancelled && fresh.length) {
          fresh.forEach((r) => seenReminderIdsRef.current.add(`${r.id}@${r.start}`))
          setReminderQueue((queue) => [...queue, ...fresh])
        }
      } catch (err) {
        console.debug("Reminders unavailable:", err)
      }
    }
    poll()
    const id = window.setInterval(poll, REMINDER_POLL_MS)
    return () => {
      cancelled = true
      window.clearInterval(id)
    }
  }, [])

  const announce = useCallback(
    (reminders) => {
      playBlip("reminder")
      speak(reminders.map((r) => r.spoken).join(" "))
    },
    [speak],
  )

  // Show queued reminders once the assistant is idle (never mid-conversation).
  useEffect(() => {
    if (phase !== "idle" || !reminderQueue.length) return
    const reminders = [...activeReminders, ...reminderQueue]
    setReminderQueue([])
    setActiveReminders(reminders)
    announce(reminderQueue)
    window.clearTimeout(repeatTimerRef.current)
    repeatTimerRef.current = window.setTimeout(() => {
      if (activeRemindersRef.current.length && phaseRef.current === "idle") {
        announce(activeRemindersRef.current)
      }
    }, REPEAT_REMINDER_MS)
  }, [phase, reminderQueue, activeReminders, announce])

  useEffect(() => () => window.clearTimeout(repeatTimerRef.current), [])

  const dismissActive = useCallback(() => {
    const ids = activeRemindersRef.current.map((r) => r.id)
    window.clearTimeout(repeatTimerRef.current)
    speakerRef.current.stop()
    setActiveReminders([])
    setPhase("idle")
    dismissReminders(ids).catch((err) => console.error("Dismiss failed:", err))
  }, [])

  const handleAudio = useCallback(
    async (base64Data) => {
      setPhase("thinking")
      setTranscript("")
      setReply("Thinking…")
      try {
        const text = (await transcribeAudio(base64Data, "en")).trim()
        if (!text) {
          setReply("I didn't hear anything. Hold the button while you speak.")
          setPhase("idle")
          return
        }
        setTranscript(`“${text}”`)
        const result = await askCalendar(text)
        setReply(result.reply)
        if (result.created) refreshAgenda()
        await speak(result.reply)
      } catch (err) {
        console.error(err)
        setReply(`Something went wrong: ${err.message}`)
        setPhase("idle")
      }
    },
    [refreshAgenda, speak],
  )

  const pressStart = useCallback(async () => {
    if (activeRemindersRef.current.length) {
      pressConsumedRef.current = true
      dismissActive()
      return
    }
    if (phaseRef.current === "thinking" || phaseRef.current === "listening") {
      pressConsumedRef.current = true
      return
    }
    pressConsumedRef.current = false
    startingRef.current = true
    releasedWhileStartingRef.current = false
    // Mark the phase synchronously so a queued reminder can't start speaking
    // (and be recorded) while the mic opens.
    phaseRef.current = "listening"
    setPhase("listening")
    setTranscript("")
    setReply("Listening…")
    speakerRef.current.stop()
    const ok = await startRecording()
    startingRef.current = false
    if (!ok) {
      setPhase("idle")
      return
    }
    if (releasedWhileStartingRef.current) {
      releasedWhileStartingRef.current = false
      await stopRecording()
      setReply("Hold the button while you speak.")
      setPhase("idle")
      return
    }
    playBlip("ping")
  }, [dismissActive, startRecording, stopRecording])

  const pressEnd = useCallback(async () => {
    if (pressConsumedRef.current) {
      pressConsumedRef.current = false
      return
    }
    if (startingRef.current) {
      releasedWhileStartingRef.current = true
      return
    }
    const audio = await stopRecording()
    if (audio?.base64Data) {
      handleAudio(audio.base64Data)
    } else {
      setPhase("idle")
      setReply("")
    }
  }, [stopRecording, handleAudio])

  const pressRef = useRef({ pressStart, pressEnd })
  pressRef.current = { pressStart, pressEnd }

  // Keyboard push-to-talk: hold Z.
  useEffect(() => {
    const down = (e) => {
      if (e.repeat || e.key.toLowerCase() !== "z") return
      e.preventDefault()
      pressRef.current.pressStart()
    }
    const up = (e) => {
      if (e.key.toLowerCase() !== "z") return
      e.preventDefault()
      pressRef.current.pressEnd()
    }
    window.addEventListener("keydown", down)
    window.addEventListener("keyup", up)
    return () => {
      window.removeEventListener("keydown", down)
      window.removeEventListener("keyup", up)
    }
  }, [])

  // Whisplay Plus button: the GPIO bridge state is polled via /api/hardware.
  useEffect(() => {
    let cancelled = false
    let unavailableCount = 0
    let pressed = false
    const poll = async () => {
      try {
        const res = await fetch("/api/hardware", { cache: "no-store" })
        if (!res.ok) throw new Error(`hardware status ${res.status}`)
        const state = await res.json()
        if (!state.enabled || state.stale) return
        unavailableCount = 0
        const now = Boolean(state.buttonPressed)
        if (now !== pressed) {
          pressed = now
          if (now) pressRef.current.pressStart()
          else pressRef.current.pressEnd()
        }
      } catch (err) {
        unavailableCount += 1
        if (unavailableCount === 1) console.debug("Hardware controls unavailable:", err)
      } finally {
        if (!cancelled) window.setTimeout(poll, unavailableCount > 10 ? 1000 : 80)
      }
    }
    poll()
    return () => {
      cancelled = true
    }
  }, [])

  return (
    <div className="calendar-envelope">
      <AgendaView agenda={agenda} now={now} />
      <section className={`assistant-panel ${phase}`}>
        {transcript && <div className="assistant-transcript">{transcript}</div>}
        <div className="assistant-reply">{reply || "Hold the button and ask about your calendar"}</div>
      </section>
      <ReminderBanner reminders={activeReminders} />
    </div>
  )
}

export default CalendarApp
