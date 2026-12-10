import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import LiveAiCoach from './LiveAiCoach'

class FakeWebSocket {
  static OPEN = 1
  static instances: FakeWebSocket[] = []
  readyState = 0
  sent: string[] = []
  closeCode: number | null = null
  onopen: (() => void) | null = null
  onmessage: ((event: MessageEvent<string>) => void) | null = null
  onclose: ((event: CloseEvent) => void) | null = null

  constructor() {
    FakeWebSocket.instances.push(this)
  }

  open() {
    this.readyState = FakeWebSocket.OPEN
    this.onopen?.()
  }

  send(message: string) {
    this.sent.push(message)
  }

  receive(payload: object) {
    this.onmessage?.({ data: JSON.stringify(payload) } as MessageEvent<string>)
  }

  close(code = 1000) {
    if (this.readyState === 3) return
    this.readyState = 3
    this.closeCode = code
    this.onclose?.({ code } as CloseEvent)
  }
}

const recentAttempts: object[] = []
const props = {
  cardId: 'a', cardTitle: 'Addition', prompt: 'Add two numbers', referenceAnswer: 'return a + b',
  code: 'def add(a, b):', language: 'python', phase: 'typing' as const, feedback: null,
  recentAttempts, onFeedbackShown: vi.fn(),
}

beforeEach(() => {
  FakeWebSocket.instances = []
  vi.useFakeTimers()
  vi.stubGlobal('WebSocket', FakeWebSocket)
})

afterEach(() => {
  vi.useRealTimers()
})

describe('LiveAiCoach', () => {
  it('times the latest edit and shows its feedback instead of closing on the first edit timer', () => {
    const { rerender } = render(<LiveAiCoach {...props} />)
    const socket = FakeWebSocket.instances[0]
    expect(screen.getByText('Connecting to live coach…')).toBeInTheDocument()
    act(() => socket.open())
    act(() => vi.advanceTimersByTime(1000))

    const updatedCode = 'def add(a, b):\n    return'
    rerender(<LiveAiCoach {...props} code={updatedCode} />)
    act(() => vi.advanceTimersByTime(1000))
    expect(JSON.parse(socket.sent.at(-1) ?? '{}')).toMatchObject({ sequence: 2, code: updatedCode })
    act(() => vi.advanceTimersByTime(29000))
    expect(socket.closeCode).toBeNull()

    act(() => socket.receive({ type: 'feedback', sequence: 2, message: 'Check the return expression.' }))
    expect(screen.getByText('Check the return expression.')).toBeInTheDocument()
    act(() => vi.advanceTimersByTime(2000))
    expect(socket.closeCode).toBeNull()
  })

  it('allows new reconnect attempts after coaching recovers', () => {
    render(<LiveAiCoach {...props} />)
    for (let index = 0; index < 2; index += 1) {
      act(() => FakeWebSocket.instances[index].close(1011))
      act(() => vi.advanceTimersByTime(1500))
      expect(FakeWebSocket.instances).toHaveLength(index + 2)
    }
    const recovered = FakeWebSocket.instances[2]
    act(() => recovered.open())
    act(() => recovered.receive({ type: 'feedback', sequence: 1, message: 'Continue with the return.' }))
    act(() => recovered.close(1011))
    act(() => vi.advanceTimersByTime(1500))
    expect(FakeWebSocket.instances).toHaveLength(4)
  })

  it('shows the failure and offers a retry after repeated disconnects', () => {
    render(<LiveAiCoach {...props} />)
    for (let index = 0; index < 2; index += 1) {
      act(() => FakeWebSocket.instances[index].close(1011))
      act(() => vi.advanceTimersByTime(1500))
    }
    act(() => FakeWebSocket.instances[2].close(1011))
    expect(screen.getByText('Live coaching connection was interrupted.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Retry live coach' }))
    expect(FakeWebSocket.instances).toHaveLength(4)
  })
})
