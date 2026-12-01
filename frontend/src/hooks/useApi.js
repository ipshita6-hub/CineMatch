import { useCallback, useEffect, useRef, useState } from 'react'
import { errorMessage } from '../services/api'

/**
 * Standard loading / error / empty / success handling for a GET call.
 * `deps` controls refetching; `enabled: false` defers the call.
 *
 * Optional polling, for state that changes on the server without the user
 * doing anything — the background embedding fit is the reason it exists.
 * Two rules keep a poll from being visible:
 *
 *   - `loading` is only ever true on the FIRST fetch. A refetch that already
 *     has data sets `refreshing` instead, so nothing re-renders as a spinner
 *     every few seconds.
 *   - a failed poll keeps the last good data and does not set `error`. One
 *     dropped request on a sleepy free-tier instance should not blank a page
 *     that is already showing something useful.
 */
export function useApi(fetcher, deps = [], {
  enabled = true,
  fallback = 'Request failed.',
  pollInterval = 0,
  pollWhile = null,
} = {}) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(enabled)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState(null)
  const mounted = useRef(true)
  const [nonce, setNonce] = useState(0)

  // Kept in refs so the polling effect does not restart on every render.
  const fetcherRef = useRef(fetcher)
  fetcherRef.current = fetcher
  const dataRef = useRef(data)
  dataRef.current = data
  const pollWhileRef = useRef(pollWhile)
  pollWhileRef.current = pollWhile

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  const run = useCallback((quiet = false) => {
    if (quiet) setRefreshing(true)
    else {
      if (dataRef.current === null) setLoading(true)
      setError(null)
    }
    return fetcherRef.current()
      .then((result) => {
        if (!mounted.current) return
        setData(result)
        setError(null)
      })
      .catch((err) => {
        if (!mounted.current) return
        // A background refresh must not destroy a good page.
        if (!quiet) setError(errorMessage(err, fallback))
      })
      .finally(() => {
        if (!mounted.current) return
        setLoading(false)
        setRefreshing(false)
      })
  }, [fallback])

  useEffect(() => {
    if (!enabled) {
      setLoading(false)
      return
    }
    run()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, enabled, nonce])

  useEffect(() => {
    if (!enabled || !pollInterval) return undefined
    let delay = pollInterval
    let timer = null

    const tick = () => {
      const predicate = pollWhileRef.current
      if (predicate && !predicate(dataRef.current)) return   // nothing left to wait for
      // A backgrounded tab should not keep poking a 0.1 CPU instance.
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
        schedule()
        return
      }
      const before = dataRef.current
      run(true).finally(() => {
        if (!mounted.current) return
        // Back off while nothing is changing; reset the moment it does.
        delay = before === dataRef.current ? Math.min(delay * 1.5, 15000) : pollInterval
        const predicateAfter = pollWhileRef.current
        if (!predicateAfter || predicateAfter(dataRef.current)) schedule()
      })
    }
    const schedule = () => {
      clearTimeout(timer)
      timer = setTimeout(tick, delay)
    }

    schedule()
    return () => clearTimeout(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, pollInterval, nonce, run])

  const reload = useCallback(() => setNonce((n) => n + 1), [])
  return { data, loading, refreshing, error, reload, setData }
}
