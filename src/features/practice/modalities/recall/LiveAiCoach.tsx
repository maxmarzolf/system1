import { useCallback, useEffect, useRef, useState } from 'react'
import { API_BASE_URL } from '@/api/client'
import type { FlowStage } from '@/features/practice/flow/practiceFlow'

export type StuckPivotTarget = Exclude<FlowStage, 'recall'>

type StuckState = {
  frontierLine: number
  frontierText: string
  reason: string
  message: string
}

type LiveAiCoachProps = {
  cardId: string
  cardTitle: string
  prompt: string
  referenceAnswer: string
  code: string
  language: string
  phase: 'typing' | 'submitted'
  tags?: string[]
  feedback: object | null
  recentAttempts: object[]
  idleThresholdMs?: number
  availablePivots?: StuckPivotTarget[]
  onFeedbackShown: () => void
  onSessionStarted?: (sessionId: number) => void
  onPivot?: (target: StuckPivotTarget, frontierLine: number) => void
}

type Observation = {
  sequence: number
  cardId: string
  cardTitle: string
  prompt: string
  referenceAnswer: string
  code: string
  language: string
  phase: 'typing' | 'submitted'
  tags: string[]
  elapsedMs: number
  feedback: object | null
  recentAttempts: object[]
}

const DEFAULT_IDLE_THRESHOLD_MS = 20_000
const EMPTY_TAGS: string[] = []
const DEFAULT_PIVOTS: StuckPivotTarget[] = ['ghost', 'microdrill', 'multiple-choice']
const PIVOT_LABELS: Record<StuckPivotTarget, string> = {
  ghost: 'Ghost this line',
  microdrill: 'Quick Microdrill',
  'multiple-choice': 'Quick MCQ',
}

const liveCoachUrl = () => {
  const url = new URL(`${API_BASE_URL}/api/coach/live-coaching`)
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
  return url.toString()
}

export default function LiveAiCoach({
  cardId, cardTitle, prompt, referenceAnswer, code, language, phase, tags = EMPTY_TAGS,
  feedback, recentAttempts, idleThresholdMs = DEFAULT_IDLE_THRESHOLD_MS,
  availablePivots = DEFAULT_PIVOTS, onFeedbackShown, onSessionStarted, onPivot,
}: LiveAiCoachProps) {
  const socketRef = useRef<WebSocket | null>(null)
  const latestObservationRef = useRef<Observation | null>(null)
  const startedAtRef = useRef<number>(Date.now())
  const sequenceRef = useRef(0)
  const lastSentSequenceRef = useRef(0)
  const displayedSequenceRef = useRef(0)
  const responseTimeoutRef = useRef<number | null>(null)
  const idleTimerRef = useRef<number | null>(null)
  const reconnectAttemptsRef = useRef(0)
  const lastErrorRef = useRef('')
  const onFeedbackShownRef = useRef(onFeedbackShown)
  const onSessionStartedRef = useRef(onSessionStarted)
  const phaseRef = useRef(phase)
  const [message, setMessage] = useState('')
  const [status, setStatus] = useState('Connecting to live coach…')
  const [stuck, setStuck] = useState<StuckState | null>(null)
  const [retry, setRetry] = useState(0)
  const [canRetry, setCanRetry] = useState(false)

  const elapsedMs = () => Math.max(0, Date.now() - startedAtRef.current)

  const clearResponseTimeout = useCallback(() => {
    if (responseTimeoutRef.current !== null) window.clearTimeout(responseTimeoutRef.current)
    responseTimeoutRef.current = null
  }, [])

  const clearIdleTimer = useCallback(() => {
    if (idleTimerRef.current !== null) window.clearTimeout(idleTimerRef.current)
    idleTimerRef.current = null
  }, [])

  const startResponseTimeout = useCallback(() => {
    clearResponseTimeout()
    responseTimeoutRef.current = window.setTimeout(() => {
      responseTimeoutRef.current = null
      lastErrorRef.current = 'The live coach took too long to respond.'
      socketRef.current?.close(4000, 'Coaching response timed out')
    }, 30000)
  }, [clearResponseTimeout])

  const scheduleIdleHeartbeat = useCallback(() => {
    clearIdleTimer()
    if (phaseRef.current !== 'typing' || idleThresholdMs <= 0) return
    idleTimerRef.current = window.setTimeout(() => {
      idleTimerRef.current = null
      if (phaseRef.current !== 'typing') return
      if (socketRef.current?.readyState === WebSocket.OPEN) {
        socketRef.current.send(JSON.stringify({
          type: 'idle',
          sequence: sequenceRef.current,
          idleMs: idleThresholdMs,
          elapsedMs: Math.max(0, Date.now() - startedAtRef.current),
        }))
      }
    }, idleThresholdMs)
  }, [clearIdleTimer, idleThresholdMs])

  useEffect(() => {
    onFeedbackShownRef.current = onFeedbackShown
    onSessionStartedRef.current = onSessionStarted
    phaseRef.current = phase
    if (phase === 'submitted') {
      clearIdleTimer()
      setStuck(null)
    }
  }, [onFeedbackShown, onSessionStarted, phase, clearIdleTimer])

  useEffect(() => {
    const observation: Observation = {
      sequence: ++sequenceRef.current,
      cardId,
      cardTitle: cardTitle.slice(0, 200),
      prompt: prompt.slice(0, 3000),
      referenceAnswer: referenceAnswer.slice(0, 12000),
      code: code.slice(0, 12000),
      language,
      phase,
      tags: tags.slice(0, 20),
      elapsedMs: elapsedMs(),
      feedback,
      recentAttempts: recentAttempts.slice(-5),
    }
    latestObservationRef.current = observation
    // A newer edit supersedes the response being timed. Start a fresh timer when it is sent.
    clearResponseTimeout()
    clearIdleTimer()
    const timer = window.setTimeout(() => {
      if (socketRef.current?.readyState === WebSocket.OPEN && lastSentSequenceRef.current < observation.sequence) {
        lastSentSequenceRef.current = observation.sequence
        setStatus('Thinking about your next move…')
        socketRef.current.send(JSON.stringify(observation))
        startResponseTimeout()
        if (phase === 'typing') scheduleIdleHeartbeat()
      }
    }, phase === 'submitted' ? 0 : 900)
    return () => window.clearTimeout(timer)
  }, [cardId, cardTitle, prompt, referenceAnswer, code, language, phase, tags, feedback, recentAttempts,
    clearResponseTimeout, clearIdleTimer, startResponseTimeout, scheduleIdleHeartbeat])

  useEffect(() => {
    let stopped = false
    const socket = new WebSocket(liveCoachUrl())
    socketRef.current = socket
    socket.onopen = () => {
      setCanRetry(false)
      setStatus('Thinking about your next move…')
      if (latestObservationRef.current) {
        lastSentSequenceRef.current = latestObservationRef.current.sequence
        socket.send(JSON.stringify(latestObservationRef.current))
        startResponseTimeout()
        if (phaseRef.current === 'typing') scheduleIdleHeartbeat()
      }
    }
    socket.onmessage = (event: MessageEvent<string>) => {
      try {
        const payload = JSON.parse(event.data) as {
          type: string
          sequence?: number
          message?: string
          sessionId?: number
          frontierLine?: number
          frontierText?: string
          reason?: string
        }
        if (payload.type === 'session' && typeof payload.sessionId === 'number') {
          onSessionStartedRef.current?.(payload.sessionId)
        } else if (payload.type === 'stuck' && typeof payload.frontierLine === 'number' && phaseRef.current === 'typing') {
          setStuck({
            frontierLine: payload.frontierLine,
            frontierText: payload.frontierText ?? '',
            reason: payload.reason ?? 'idle_after_hint',
            message: payload.message ?? `Stuck around line ${payload.frontierLine}.`,
          })
        } else if (payload.type === 'error') {
          lastErrorRef.current = payload.message ?? 'Live coaching is unavailable right now.'
          clearResponseTimeout()
          setStatus(lastErrorRef.current)
        } else if (payload.type === 'feedback'
          && typeof payload.message === 'string'
          && typeof payload.sequence === 'number'
          && payload.sequence > displayedSequenceRef.current) {
          displayedSequenceRef.current = payload.sequence
          setMessage(payload.message)
          const upToDate = payload.sequence >= (latestObservationRef.current?.sequence ?? 0)
          setStatus(upToDate ? '' : 'Updating guidance…')
          if (upToDate) clearResponseTimeout()
          lastErrorRef.current = ''
          reconnectAttemptsRef.current = 0
          if (phaseRef.current === 'typing') {
            onFeedbackShownRef.current()
            scheduleIdleHeartbeat()
          }
        }
      } catch {
        setStatus('Live coaching sent an unreadable update.')
      }
    }
    socket.onclose = (event) => {
      clearResponseTimeout()
      clearIdleTimer()
      if (stopped) return
      socketRef.current = null
      if (event.code !== 1008 && reconnectAttemptsRef.current < 2) {
        reconnectAttemptsRef.current += 1
        setStatus('Reconnecting to live coach…')
        window.setTimeout(() => {
          if (!stopped) setRetry((value) => value + 1)
        }, 1500)
      } else {
        setStatus(lastErrorRef.current || 'Live coaching connection was interrupted.')
        setCanRetry(true)
      }
    }
    return () => {
      stopped = true
      socketRef.current = null
      clearResponseTimeout()
      clearIdleTimer()
      socket.close()
    }
  }, [cardId, retry, clearResponseTimeout, clearIdleTimer, startResponseTimeout, scheduleIdleHeartbeat])

  const triggerPivot = (target: StuckPivotTarget) => {
    if (!stuck) return
    if (socketRef.current?.readyState === WebSocket.OPEN) {
      socketRef.current.send(JSON.stringify({
        type: 'pivot',
        target,
        frontierLine: stuck.frontierLine,
        elapsedMs: elapsedMs(),
      }))
    }
    const line = stuck.frontierLine
    setStuck(null)
    onPivot?.(target, line)
  }

  return <div className="live-ai-coach" role="status" aria-live="polite">
    {message && <p>{message}</p>}
    {status && <span className="live-ai-coach-status">{status}</span>}
    {stuck && phase === 'typing' && availablePivots.length > 0 && onPivot && (
      <div className="live-ai-coach-escalation">
        <span className="live-ai-coach-escalation-text">{stuck.message}</span>
        <div className="live-ai-coach-actions">
          {availablePivots.map((target) => (
            <button
              key={target}
              type="button"
              className="secondary live-ai-coach-pivot"
              onClick={() => triggerPivot(target)}
            >
              {PIVOT_LABELS[target]}
            </button>
          ))}
          <button
            type="button"
            className="secondary live-ai-coach-dismiss"
            onClick={() => setStuck(null)}
          >
            Keep going
          </button>
        </div>
      </div>
    )}
    {canRetry && <button type="button" className="secondary" onClick={() => {
      reconnectAttemptsRef.current = 0
      setCanRetry(false)
      setStatus('Connecting to live coach…')
      setRetry((value) => value + 1)
    }}>Retry live coach</button>}
  </div>
}
