import { useEffect, useRef, useState } from 'react'
import type { WsEventEnvelope } from '../types/runa'

export function useWebSocketEvents(
  onEvent: (evt: WsEventEnvelope) => void,
): { connected: boolean; lastEventAt: string | null } {
  const [connected, setConnected] = useState(false)
  const [lastEventAt, setLastEventAt] = useState<string | null>(null)
  const onEventRef = useRef(onEvent)
  useEffect(() => {
    onEventRef.current = onEvent
  }, [onEvent])

  useEffect(() => {
    let unmounted = false
    let ws: WebSocket | null = null
    let pingTimer: number | null = null
    let reconnectTimer: number | null = null
    let retryAttempt = 0

    const clearTimers = () => {
      if (pingTimer !== null) {
        window.clearInterval(pingTimer)
        pingTimer = null
      }
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer)
        reconnectTimer = null
      }
    }

    const connect = () => {
      if (unmounted) return
      const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
      const url = `${protocol}//${window.location.host}/ws/events?client_id=web_console_01`
      try {
        ws = new WebSocket(url)
      } catch {
        scheduleReconnect()
        return
      }

      ws.onopen = () => {
        if (unmounted) return
        retryAttempt = 0
        setConnected(true)
        pingTimer = window.setInterval(() => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'PING' }))
          }
        }, 25000)
      }

      ws.onmessage = (msg) => {
        if (unmounted) return
        try {
          const parsed = JSON.parse(String(msg.data)) as WsEventEnvelope
          if (parsed && typeof parsed.event_type === 'string') {
            setLastEventAt(parsed.timestamp ?? new Date().toISOString())
            if (parsed.event_type !== 'PONG') {
              onEventRef.current(parsed)
            }
          }
        } catch {
          // Ignore malformed WS frames
        }
      }

      ws.onerror = () => {
        // Handled in onclose
      }

      ws.onclose = () => {
        if (pingTimer !== null) {
          window.clearInterval(pingTimer)
          pingTimer = null
        }
        if (unmounted) return
        setConnected(false)
        scheduleReconnect()
      }
    }

    const scheduleReconnect = () => {
      if (unmounted) return
      const delay = Math.min(6000, 1200 + retryAttempt * 1200)
      retryAttempt += 1
      reconnectTimer = window.setTimeout(connect, delay)
    }

    connect()

    return () => {
      unmounted = true
      clearTimers()
      if (ws) {
        ws.onclose = null
        ws.close()
      }
    }
  }, [])

  return { connected, lastEventAt }
}
