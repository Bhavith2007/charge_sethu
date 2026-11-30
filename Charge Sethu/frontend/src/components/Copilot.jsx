import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { useApp } from '../store'

const SR = typeof window !== 'undefined' ? window.SpeechRecognition || window.webkitSpeechRecognition : null
const SS = typeof window !== 'undefined' ? window.speechSynthesis : null

const Mic = ({ className = 'h-5 w-5' }) => (
  <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><rect x="9" y="3" width="6" height="12" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></svg>
)

const SpeakerIcon = ({ className = 'h-3.5 w-3.5' }) => (
  <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" />
    <path d="M15.54 8.46a5 5 0 0 1 0 7.07" />
    <path d="M19.07 4.93a10 10 0 0 1 0 14.14" />
  </svg>
)

function cleanForSpeech(text) {
  return (text || '')
    .replace(/[`*_#]+/g, ' ')
    .replace(/₹\s*(\d+(?:\.\d+)?)/g, '$1 rupees')
    .replace(/\/kWh\b/gi, ' per kilowatt hour')
    .replace(/\bkWh\b/gi, ' kilowatt hours')
    .replace(/\bkW\b/gi, ' kilowatts')
    .replace(/\bkm\b/gi, ' kilometres')
    .replace(/(\d+(?:\.\d+)?)\s*%/g, '$1 percent')
    .replace(/\s+/g, ' ')
    .trim()
}

function chunkText(text, maxLen = 180) {
  const sentences = text.match(/[^.!?]+[.!?]*\s*/g) || [text]
  const chunks = []
  let buf = ''
  for (const s of sentences) {
    const part = s.trim()
    if (!part) continue
    if ((buf + ' ' + part).trim().length <= maxLen) {
      buf = (buf ? buf + ' ' : '') + part
    } else {
      if (buf) chunks.push(buf)
      buf = part
    }
  }
  if (buf) chunks.push(buf)
  return chunks.length ? chunks : [text]
}

function pickEnglishVoice(voices) {
  if (!voices?.length) return null
  const en = voices.filter((v) => v.lang && v.lang.toLowerCase().startsWith('en'))
  if (!en.length) return null
  const score = (v) => {
    let s = 0
    const l = v.lang.toLowerCase()
    const n = (v.name || '').toLowerCase()
    if (l === 'en-in') s += 40
    else if (l === 'en-gb' || l === 'en-us') s += 25
    else s += 10
    if (n.includes('natural') || n.includes('neural') || n.includes('google') || n.includes('microsoft')) s += 20
    if (v.localService) s += 5
    return s
  }
  return [...en].sort((a, b) => score(b) - score(a))[0]
}

function playFallbackTone() {
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext
    if (!Ctx) return
    const ctx = new Ctx()
    const osc = ctx.createOscillator()
    const gain = ctx.createGain()
    osc.type = 'sine'
    osc.frequency.setValueAtTime(523.25, ctx.currentTime)
    osc.frequency.exponentialRampToValueAtTime(659.25, ctx.currentTime + 0.12)
    gain.gain.setValueAtTime(0.06, ctx.currentTime)
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.22)
    osc.connect(gain)
    gain.connect(ctx.destination)
    osc.start()
    osc.stop(ctx.currentTime + 0.23)
    setTimeout(() => ctx.close().catch(() => {}), 350)
  } catch { /* ignore */ }
}

export default function Copilot() {
  const app = useApp()
  const [open, setOpen] = useState(false)
  const [msgs, setMsgs] = useState([])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [listening, setListening] = useState(false)
  const [speaking, setSpeaking] = useState(false)
  const [speak, setSpeak] = useState(true)
  const [handsFree, setHandsFree] = useState(false)
  const [pending, setPending] = useState(null)
  const [mode, setMode] = useState(null)
  const [voiceErr, setVoiceErr] = useState('')
  const [ttsBlocked, setTtsBlocked] = useState(false)

  const rec = useRef(null)
  const end = useRef(null)
  const voicesRef = useRef([])
  const utteranceRef = useRef(null)
  const speechQueueRef = useRef([])
  const speechTokenRef = useRef(0)
  const startTimerRef = useRef(null)
  const heartbeatRef = useRef(null)
  const sentFinalRef = useRef(false)
  const live = useRef({})
  live.current = { msgs, pending, speak, handsFree, busy, listening, speaking }
  const isHost = app.user?.role === 'host'

  useEffect(() => {
    if (!SS) return
    const syncVoices = () => { voicesRef.current = SS.getVoices() || [] }
    syncVoices()
    SS.addEventListener?.('voiceschanged', syncVoices)
    return () => SS.removeEventListener?.('voiceschanged', syncVoices)
  }, [])

  const stopSpeaking = useCallback(() => {
    speechTokenRef.current += 1
    speechQueueRef.current = []
    if (startTimerRef.current) { clearTimeout(startTimerRef.current); startTimerRef.current = null }
    if (heartbeatRef.current) { clearInterval(heartbeatRef.current); heartbeatRef.current = null }
    utteranceRef.current = null
    if (SS) {
      try { SS.cancel() } catch { /* ignore */ }
    }
    setSpeaking(false)
  }, [])

  // Prime Web Speech API synchronously inside a user gesture so async replies can speak reliably
  const primeSpeech = useCallback(() => {
    if (!SS || !live.current.speak) return
    try {
      SS.resume?.()
      if (!SS.speaking && !SS.pending) {
        const u = new SpeechSynthesisUtterance('')
        u.volume = 0
        SS.speak(u)
      }
    } catch { /* ignore */ }
  }, [])

  useEffect(() => { end.current?.scrollIntoView({ behavior: 'smooth' }) }, [msgs, busy, speaking, open])
  useEffect(() => () => { rec.current?.abort(); stopSpeaking() }, [stopSpeaking])
  useEffect(() => {
    if (open && msgs.length === 0) {
      setMsgs([{
        role: 'assistant',
        text: isHost
          ? "Hi, I can summarise your bookings and earnings, or change a charger price. Try: set Kavitha's Courtyard to 10 rupees."
          : 'Hi, I can plan a trip with charging stops, find compatible chargers, compare prices, and book a slot. Try: I am travelling from Coimbatore to Ooty, my battery is at 20 percent.',
      }])
    }
  }, [open, isHost, msgs.length])

  const afterSpeak = useCallback(() => {
    if (heartbeatRef.current) { clearInterval(heartbeatRef.current); heartbeatRef.current = null }
    setSpeaking(false)
    if (live.current.handsFree && !live.current.busy) {
      setTimeout(() => { if (live.current.handsFree && !live.current.listening) listen() }, 180)
    }
  }, [])

  const speakChunkQueue = useCallback((token, useFallbackVoice = false) => {
    if (token !== speechTokenRef.current) return
    if (!SS) {
      playFallbackTone()
      setTtsBlocked(true)
      afterSpeak()
      return
    }
    const next = speechQueueRef.current.shift()
    if (!next) {
      utteranceRef.current = null
      afterSpeak()
      return
    }
    const u = new SpeechSynthesisUtterance(next)
    const voice = useFallbackVoice ? null : pickEnglishVoice(voicesRef.current.length ? voicesRef.current : SS.getVoices())
    if (voice) {
      u.voice = voice
      u.lang = voice.lang || 'en-IN'
    } else {
      u.lang = 'en-IN'
    }
    u.rate = 1.02
    u.pitch = 1.0
    u.volume = 1.0
    utteranceRef.current = u

    let settled = false
    const watchdog = setTimeout(() => {
      if (!settled && token === speechTokenRef.current) {
        settled = true
        speakChunkQueue(token, useFallbackVoice)
      }
    }, Math.max(8000, next.length * 120))

    u.onstart = () => {
      if (token === speechTokenRef.current) {
        setSpeaking(true)
        setTtsBlocked(false)
      }
    }
    u.onend = () => {
      if (settled) return
      settled = true
      clearTimeout(watchdog)
      if (token === speechTokenRef.current) speakChunkQueue(token, useFallbackVoice)
    }
    u.onerror = (ev) => {
      if (settled) return
      settled = true
      clearTimeout(watchdog)
      if (token !== speechTokenRef.current) return
      if (ev?.error === 'interrupted' || ev?.error === 'canceled') {
        setSpeaking(false)
        return
      }
      if (!useFallbackVoice && ev?.error !== 'not-allowed') {
        // Retry same chunk without pinned voice as natural fallback
        speechQueueRef.current.unshift(next)
        speakChunkQueue(token, true)
        return
      }
      if (ev?.error === 'not-allowed') setTtsBlocked(true)
      playFallbackTone()
      utteranceRef.current = null
      afterSpeak()
    }

    try {
      SS.resume?.()
      SS.speak(u)
    } catch {
      clearTimeout(watchdog)
      playFallbackTone()
      afterSpeak()
    }
  }, [afterSpeak])

  const say = useCallback((rawText, force = false) => {
    if ((!live.current.speak && !force) || !rawText) {
      afterSpeak()
      return
    }
    const spoken = cleanForSpeech(rawText)
    if (!spoken) {
      afterSpeak()
      return
    }
    if (!SS) {
      playFallbackTone()
      setTtsBlocked(true)
      afterSpeak()
      return
    }
    stopSpeaking()
    const token = speechTokenRef.current
    speechQueueRef.current = chunkText(spoken)
    setSpeaking(true)
    // Delay slightly after SS.cancel() so Chromium doesn't drop the utterance
    startTimerRef.current = setTimeout(() => {
      if (token !== speechTokenRef.current) return
      if (heartbeatRef.current) clearInterval(heartbeatRef.current)
      heartbeatRef.current = setInterval(() => {
        if (SS.speaking && !SS.paused) {
          try { SS.pause(); SS.resume() } catch { /* ignore */ }
        }
      }, 10000)
      speakChunkQueue(token, false)
    }, 60)
  }, [afterSpeak, speakChunkQueue, stopSpeaking])

  const send = async (raw) => {
    const t = (raw ?? text).trim()
    if (!t || live.current.busy) return
    primeSpeech()
    stopSpeaking()
    setVoiceErr('')
    setText('')
    const history = [...live.current.msgs, { role: 'user', text: t }]
    setMsgs(history)
    setBusy(true)
    try {
      const r = await api.copilot({
        messages: history.slice(-12).map((m) => ({ role: m.role, text: m.text })),
        vehicle_id: app.vehicleId,
        battery: app.battery,
        origin: app.origin,
        destination: app.destination,
        corridor_km: app.corridorKm,
        reserve_pct: app.reservePct,
        selected_charger_id: app.selected?.id,
        pending: live.current.pending,
      })
      setMode(r.mode)
      setPending(r.pending)
      setMsgs((m) => [...m, { role: 'assistant', text: r.reply, note: r.note }])
      app.applyActions(r.actions)
      if (r.actions?.some((a) => a.type === 'booked' || a.type === 'cancel_pending')) setPending(null)
      say(r.reply)
    } catch (e) {
      const m = e.status === 401 ? 'Your session expired. Please sign in again.' : `Something went wrong: ${e.message}`
      setMsgs((x) => [...x, { role: 'assistant', text: m }])
      say(m)
    } finally {
      setBusy(false)
    }
  }

  function listen() {
    if (!SR) {
      const msg = "This browser doesn't support voice input. Chrome or Edge will work; you can also type below."
      setVoiceErr(msg)
      setMsgs((m) => [...m, { role: 'assistant', text: msg }])
      return
    }
    primeSpeech()
    stopSpeaking()
    setVoiceErr('')
    if (rec.current) {
      try { rec.current.abort() } catch { /* ignore */ }
      rec.current = null
    }
    sentFinalRef.current = false
    const r = new SR()
    r.lang = 'en-IN'
    r.interimResults = true
    r.continuous = false
    r.maxAlternatives = 1
    r.onstart = () => setListening(true)
    r.onend = () => { setListening(false); rec.current = null }
    r.onerror = (e) => {
      setListening(false)
      rec.current = null
      if (e.error === 'aborted') return
      const map = {
        'not-allowed': 'Microphone permission was blocked. Allow microphone access in the address bar and try again.',
        'service-not-allowed': 'Speech recognition service is blocked in this browser. You can type your message below.',
        'audio-capture': 'No microphone was found. Check your audio input device or type your message below.',
        'no-speech': 'I did not hear anything. Tap the mic and speak clearly, or type below.',
        network: 'Speech recognition needs a network connection in this browser. You can type below.',
      }
      setVoiceErr(map[e.error] || `Voice input error (${e.error}). You can type below.`)
    }
    r.onresult = (e) => {
      let transcript = ''
      let hasFinal = false
      for (let i = e.resultIndex; i < e.results.length; i += 1) {
        transcript += e.results[i][0].transcript
        if (e.results[i].isFinal) hasFinal = true
      }
      const cleaned = transcript.trim()
      if (cleaned) setText(cleaned)
      if (hasFinal && cleaned && !sentFinalRef.current) {
        sentFinalRef.current = true
        try { r.stop() } catch { /* ignore */ }
        send(cleaned)
      }
    }
    rec.current = r
    try {
      r.start()
    } catch {
      setListening(false)
      setVoiceErr('Could not start microphone. Please try again or type below.')
    }
  }

  const confirm = (yes) => {
    primeSpeech()
    send(yes ? 'yes, confirm' : 'no, cancel')
  }

  const statusLabel = listening ? 'Listening…' : busy ? 'Thinking…' : speaking ? 'Speaking…' : mode === 'gemini' ? 'Live with Gemini' : mode === 'demo' ? 'Demo voice brain' : app.health?.gemini ? 'Gemini ready' : 'Voice ready'
  const lastAssistant = [...msgs].reverse().find((m) => m.role === 'assistant')

  return (
    <>
      {!open && (
        <button onClick={() => { setOpen(true); primeSpeech() }} aria-label="Open voice copilot" className="fixed bottom-5 right-5 z-40 flex items-center gap-2 rounded-full bg-ink py-3 pl-4 pr-5 text-white shadow-xl transition hover:bg-grape">
          <span className="grid h-9 w-9 place-items-center rounded-full bg-marigold text-ink"><Mic /></span>
          <span className="font-display text-sm font-bold">Ask Copilot</span>
        </button>
      )}
      {open && (
        <section aria-label="Voice copilot" className="fixed bottom-0 right-0 z-40 flex h-[min(660px,88vh)] w-full flex-col overflow-hidden rounded-t-3xl border border-line bg-white shadow-2xl sm:bottom-5 sm:right-5 sm:w-[410px] sm:rounded-3xl">
          <header className="flex items-center justify-between bg-ink px-4 py-3 text-white">
            <div>
              <p className="font-display text-lg font-bold leading-none">Charge Sethu Copilot</p>
              <div className="mt-1.5 flex items-center gap-2 text-xs text-white/75">
                <span className={`inline-block h-2 w-2 rounded-full ${listening ? 'bg-hibiscus animate-ping' : busy ? 'bg-marigold animate-pulse' : speaking ? 'bg-peacock animate-pulse' : 'bg-white/40'}`} />
                <span>{statusLabel}</span>
              </div>
            </div>
            <div className="flex items-center gap-1.5">
              {speaking && (
                <button type="button" onClick={stopSpeaking} className="chip border-hibiscus bg-hibiscus text-white" aria-label="Stop speaking">
                  Stop
                </button>
              )}
              <button
                type="button"
                onClick={() => {
                  const next = !speak
                  setSpeak(next)
                  if (!next) stopSpeaking()
                  else primeSpeech()
                }}
                className={`chip ${speak ? 'bg-marigold text-ink border-marigold' : ''}`}
                aria-pressed={speak}
              >
                {speak ? 'Voice on' : 'Voice off'}
              </button>
              <button type="button" onClick={() => { setOpen(false); rec.current?.abort(); setHandsFree(false); stopSpeaking() }} aria-label="Close copilot" className="grid h-8 w-8 place-items-center rounded-full bg-white/10 hover:bg-white/20">✕</button>
            </div>
          </header>

          <div className="scroll-thin flex-1 space-y-3 overflow-y-auto bg-mist p-4" aria-live="polite">
            {msgs.map((m, i) => (
              <div key={i} className={m.role === 'user' ? 'flex justify-end' : 'flex flex-col items-start gap-1'}>
                <div className={`max-w-[88%] rounded-2xl px-3.5 py-2 text-sm leading-relaxed ${m.role === 'user' ? 'rounded-br-md bg-ink text-white' : 'rounded-bl-md bg-white text-ink shadow-sm'}`}>
                  <p>{m.text}</p>
                  {m.note && <span className="mt-1 block text-xs text-hibiscus">{m.note}</span>}
                </div>
                {m.role === 'assistant' && (
                  <button type="button" onClick={() => { primeSpeech(); say(m.text, true) }} className="ml-1 inline-flex items-center gap-1 text-[11px] font-semibold text-ink/55 hover:text-ink" aria-label="Speak message aloud">
                    <SpeakerIcon /> <span>Speak</span>
                  </button>
                )}
              </div>
            ))}

            {ttsBlocked && lastAssistant && !speaking && (
              <button type="button" onClick={() => { primeSpeech(); say(lastAssistant.text, true) }} className="inline-flex items-center gap-2 rounded-full border border-marigold bg-marigold/20 px-3 py-1.5 text-xs font-bold text-ink">
                <SpeakerIcon /> Tap to hear assistant reply
              </button>
            )}

            {pending && !busy && (
              <div className="rounded-2xl border-2 border-marigold bg-white p-3 text-sm">
                <p className="font-bold">{pending.charger_name}</p>
                <p className="text-ink/70">{pending.date} · {pending.label} · about {pending.est_kwh} kWh · ₹{pending.est_cost}</p>
                <div className="mt-2 flex gap-2">
                  <button className="btn-accent" style={{ background: '#FFB400' }} onClick={() => confirm(true)}>Confirm booking</button>
                  <button className="btn-ghost" onClick={() => confirm(false)}>Not now</button>
                </div>
              </div>
            )}

            {busy && (
              <div className="inline-flex items-center gap-2 rounded-2xl rounded-bl-md bg-white px-3.5 py-2 text-xs font-semibold text-ink/60 shadow-sm">
                <span className="h-2 w-2 rounded-full bg-marigold animate-bounce" />
                <span>Thinking…</span>
              </div>
            )}

            {speaking && !busy && (
              <div className="inline-flex items-center gap-2 rounded-2xl rounded-bl-md bg-white px-3.5 py-2 text-xs font-semibold text-[#007a71] shadow-sm">
                <span className="flex items-end gap-0.5 h-3">
                  <span className="w-0.5 h-2 bg-peacock animate-pulse" />
                  <span className="w-0.5 h-3 bg-peacock animate-pulse" />
                  <span className="w-0.5 h-1.5 bg-peacock animate-pulse" />
                </span>
                <span>Speaking aloud…</span>
                <button type="button" onClick={stopSpeaking} className="ml-1 underline">Interrupt</button>
              </div>
            )}

            {voiceErr && (
              <p role="status" className="rounded-xl bg-hibiscus/10 px-3 py-2 text-xs font-semibold text-hibiscus">{voiceErr}</p>
            )}
            <div ref={end} />
          </div>

          <form onSubmit={(e) => { e.preventDefault(); send() }} className="border-t border-line bg-white p-3">
            {!isHost && msgs.length <= 1 && (
              <div className="mb-2 flex flex-wrap gap-1.5">
                <button type="button" onClick={() => send('Find all charging stations between Coimbatore and Ooty.')} className="chip hover:border-ink">
                  Stations: Coimbatore → Ooty
                </button>
                <button type="button" onClick={() => send('I am travelling from Coimbatore to Ooty. My battery is at 20%. Find a compatible charging station.')} className="chip hover:border-ink">
                  Coimbatore → Ooty (20%)
                </button>
              </div>
            )}
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={listening ? () => { try { rec.current?.stop() } catch { /* ignore */ } } : listen}
                aria-label={listening ? 'Stop listening' : 'Start talking'}
                className={`grid h-12 w-12 shrink-0 place-items-center rounded-full text-white transition ${listening ? 'mic-pulse bg-hibiscus' : 'bg-ink hover:bg-grape'}`}
              >
                <Mic className="h-6 w-6" />
              </button>
              <input
                className="field"
                value={text}
                onChange={(e) => {
                  if (speaking) stopSpeaking()
                  setText(e.target.value)
                }}
                placeholder={listening ? 'Listening in English…' : 'Speak or type your message'}
                aria-label="Message the copilot"
              />
              <button className="btn-ink" disabled={busy || !text.trim()}>Send</button>
            </div>
            <label className="mt-2 flex cursor-pointer items-center gap-2 text-xs text-ink/60">
              <input type="checkbox" checked={handsFree} onChange={(e) => { setHandsFree(e.target.checked); if (e.target.checked) listen() }} />
              Hands-free: keep listening after each reply
            </label>
          </form>
        </section>
      )}
    </>
  )
}
