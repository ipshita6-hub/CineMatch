import { useEffect, useRef, useState } from 'react'
import { useApi } from './useApi'
import { userApi } from '../services/api'

/**
 * Watches the account's personalisation state while its embedding is fitted.
 *
 * Fitting moved off the onboarding request onto a background worker, so the
 * answer to "is my model ready" arrives after the page has already loaded.
 * This polls for it and reports the edge, so a page can quietly swap its
 * popularity rows for personalised ones without a reload or a spinner.
 *
 * Every field is defaulted, because the frontend and the API deploy separately:
 * against a backend that predates the background worker, `fit_pending` is
 * simply absent and this behaves exactly like a plain status call.
 */
export function useFitStatus({ enabled = true } = {}) {
  const status = useApi(() => userApi.status(), [], {
    enabled,
    pollInterval: 3000,
    pollWhile: (d) => d?.fit_pending === true,
  })

  const pending = status.data?.fit_pending ?? false
  const [justFitted, setJustFitted] = useState(false)
  const wasPending = useRef(false)

  useEffect(() => {
    // The transition pending -> not pending is the signal to refetch anything
    // that was computed from the old, unpersonalised state.
    if (wasPending.current && !pending) setJustFitted(true)
    wasPending.current = pending
  }, [pending])

  return {
    ...status,
    pending,
    fitStatus: status.data?.fit_status ?? 'ready',
    fitError: status.data?.fit_error ?? null,
    justFitted,
    acknowledgeFit: () => setJustFitted(false),
  }
}
