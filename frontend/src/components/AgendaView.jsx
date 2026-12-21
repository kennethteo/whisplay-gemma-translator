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

import React from "react"

const pad = (n) => String(n).padStart(2, "0")

export function clockText(now) {
  return `${pad(now.getHours())}:${pad(now.getMinutes())}`
}

function isSameDay(a, b) {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate()
}

// "now", "in 25 min", "in 2 h 5 min", "tomorrow 9 AM", or "Mon 9 AM".
export function relativeWhen(event, now) {
  const start = new Date(event.start)
  const end = new Date(event.end)
  const minutes = Math.round((start - now) / 60000)
  if (minutes <= 0 && end > now) return "now"
  if (isSameDay(start, now)) {
    if (minutes < 60) return `${event.time} · in ${minutes} min`
    const hours = Math.floor(minutes / 60)
    const rest = minutes % 60
    return `${event.time} · in ${hours} h${rest ? ` ${rest} min` : ""}`
  }
  const tomorrow = new Date(now)
  tomorrow.setDate(now.getDate() + 1)
  if (isSameDay(start, tomorrow)) return `tomorrow ${event.time}`
  return `${start.toLocaleDateString("en-US", { weekday: "short" })} ${event.time}`
}

function statusText(agenda) {
  if (!agenda) return "Connecting…"
  if (!agenda.authorized) return "Not connected — run calendar_auth.py"
  if (!agenda.online) {
    const sync = agenda.lastSync ? ` · last sync ${clockText(new Date(agenda.lastSync))}` : ""
    return `Offline${sync}`
  }
  return ""
}

// Clock, the next event in large type, and the rest of today's events.
export default function AgendaView({ agenda, now }) {
  const next = agenda?.next
  const today = agenda?.today || []
  const status = statusText(agenda)
  return (
    <>
      <header className="calendar-clock">
        <span className="clock-time">{clockText(now)}</span>
        <span className="clock-date">
          {now.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" })}
        </span>
      </header>

      <section className="next-event">
        <div className="section-label">Next</div>
        {next ? (
          <>
            <div className="next-title">{next.title}</div>
            <div className="next-when">{relativeWhen(next, now)}</div>
          </>
        ) : (
          <div className="next-when">Nothing coming up</div>
        )}
      </section>

      <section className="agenda-section">
        <div className="section-label">Today</div>
        {today.length ? (
          <ul className="agenda-list">
            {today.map((event) => (
              <li className="agenda-item" key={`${event.id}-${event.start}`}>
                <span className="agenda-time">{event.time}</span>
                <span className="agenda-title">{event.title}</span>
              </li>
            ))}
          </ul>
        ) : (
          <div className="agenda-empty">No more events today</div>
        )}
      </section>

      {status && <div className="status-line">{status}</div>}
    </>
  )
}
