import { useCallback, useEffect, useRef, useState } from 'react'
import { API_BASE_URL } from '@/api/client'

type LiveAiCoachProps = {
  cardId: string
  cardTitle: string
  prompt: string
  referenceAnswer: string
  code: string
  language: string
  phase: 'typing' | 'submitted'
  feedback: object | null
  recentAttempts: object[]
  onFeedbackShown: () => void
}

type Observation = Omit<LiveAiCoachProps, 'onFeedbackShown'> & { sequence: number }

const liveCoachUrl = () => {
  const url = new URL(`${API_BASE_URL}/api/coach/live-coaching`)
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
  return url.toString()
}

export default function LiveAiCoach({
  cardId, cardTitle, prompt, referenceAnswer, code, language, phase,
  feedback, recentAttempts, onFeedbackShown,
}: LiveAiCoachProps) {
  const socketRef = useRef<WebSocket | null>(null)
  const latestObservationRef = useRef<Observation | null>(null)
  const sequenceRef = useRef(0)
  const displayedSequenceRef = useRef(0)
  const responseTimeoutRef = useRef<number | null>(null)
  const reconnectAttemptsRef = useRef(0)
  const lastErrorRef = useRef('')
  const onFeedbackShownRef = useRef(onFeedbackShown)
  const phaseRef = useRef(phase)
  const [message, setMessage] = useState('')
  const [status, setStatus] = useState('Connecting to live coach…')
  const [retry, setRetry] = useState(0)
  const [canRetry, setCanRetry] = useState(false)

  const clearResponseTimeout = useCallback(() => {
    if (responseTimeoutRef.current !== null) window.clearTimeout(responseTimeoutRef.current)
    responseTimeoutRef.current = null
  }, [])

  const startResponseTimeout = useCallback(() => {
    clearResponseTimeout()
    responseTimeoutRef.current = window.setTimeout(() => {
      responseTimeoutRef.current = null
      lastErrorRef.current = 'The live coach took too long to respond.'
      socketRef.current?.close(4000, 'Coaching response timed out')
    }, 30000)
  }, [clearResponseTimeout])

  useEffect(() => {
    onFeedbackShownRef.current = onFeedbackShown
    phaseRef.current = phase
  }, [onFeedbackShown, phase])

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
      feedback,
      recentAttempts: recentAttempts.slice(-5),
    }
    latestObservationRef.current = observation
    // A newer edit supersedes the response being timed. Start a fresh timer when it is sent.
    clearResponseTimeout()
    const timer = window.setTimeout(() => {
      if (socketRef.current?.readyState === WebSocket.OPEN) {
        setStatus('Thinking about your next move…')
        socketRef.current.send(JSON.stringify(observation))
        startResponseTimeout()
      }
    }, phase === 'submitted' ? 0 : 900)
    return () => window.clearTimeout(timer)
  }, [cardId, cardTitle, prompt, referenceAnswer, code, language, phase, feedback, recentAttempts,
    clearResponseTimeout, startResponseTimeout])

  useEffect(() => {
    let stopped = false
    const socket = new WebSocket(liveCoachUrl())
    socketRef.current = socket
    socket.onopen = () => {
      setCanRetry(false)
      setStatus('Thinking about your next move…')
      if (latestObservationRef.current) {
        socket.send(JSON.stringify(latestObservationRef.current))
        startResponseTimeout()
      }
    }
    socket.onmessage = (event: MessageEvent<string>) => {
      try {
        const payload = JSON.parse(event.data) as { type: string; sequence?: number; message?: string }
        if (payload.type === 'error') {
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
          if (phaseRef.current === 'typing') onFeedbackShownRef.current()
        }
      } catch {
        setStatus('Live coaching sent an unreadable update.')
      }
    }
    socket.onclose = (event) => {
      clearResponseTimeout()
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
      socket.close()
    }
  }, [cardId, retry, clearResponseTimeout, startResponseTimeout])

  return <div className="live-ai-coach" role="status" aria-live="polite">
    {message && <p>{message}</p>}
    {status && <span className="live-ai-coach-status">{status}</span>}
    {canRetry && <button type="button" className="secondary" onClick={() => {
      reconnectAttemptsRef.current = 0
      setCanRetry(false)
      setStatus('Connecting to live coach…')
      setRetry((value) => value + 1)
    }}>Retry live coach</button>}
  </div>
}
