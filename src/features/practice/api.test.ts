import { afterEach, describe, expect, it, vi } from 'vitest'
import { requestSkillMapDrillsStream } from './api'

const body = { questionType: 'playlist:live', count: 2, skillMap: [], llmProvider: '' }

/** A streamed response whose network chunks are exactly `chunks`. */
const streamed = (chunks: string[]) =>
  new Response(new ReadableStream({
    start(controller) {
      const encoder = new TextEncoder()
      chunks.forEach((chunk) => controller.enqueue(encoder.encode(chunk)))
      controller.close()
    },
  }))

const drillEvent = (index: number) => `event: drill\ndata: ${JSON.stringify({ index, total: 2, drill: { id: `d${index}` } })}\n\n`

describe('requestSkillMapDrillsStream', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('keeps an event that is split across network chunks', async () => {
    const [first, second] = [drillEvent(0), drillEvent(1)]
    const afterEventLine = first.indexOf('\n') + 1
    vi.stubGlobal('fetch', vi.fn(async () => streamed([first.slice(0, afterEventLine), first.slice(afterEventLine, -1), first.slice(-1) + second])))
    const seen: string[] = []
    const result = await requestSkillMapDrillsStream(body, (drill) => seen.push(drill.id))
    expect(seen).toEqual(['d0', 'd1'])
    expect(result.drills).toHaveLength(2)
  })

  it('cancels the request with the deck, so the server stops generating', async () => {
    const fetchMock = vi.fn<(request: Request) => Promise<Response>>(async () => streamed([drillEvent(0)]))
    vi.stubGlobal('fetch', fetchMock)
    const abandoned = new AbortController()
    await requestSkillMapDrillsStream(body, () => {}, abandoned.signal)
    abandoned.abort()
    expect(fetchMock.mock.calls[0][0].signal.aborted).toBe(true)
  })
})
