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

// Full-screen reminder. Any button or Z press dismisses it.
export default function ReminderBanner({ reminders }) {
  if (!reminders.length) return null
  return (
    <div className="reminder-banner" role="alert">
      <div className="section-label">Reminder</div>
      {reminders.map((reminder) => (
        <div key={reminder.id}>
          <div className="reminder-title">{reminder.title}</div>
          <div className="reminder-time">
            {new Date(reminder.start).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })}
          </div>
        </div>
      ))}
      <div className="reminder-hint">Press the button to dismiss</div>
    </div>
  )
}
