import { BookOpen, LogIn, ShieldAlert } from 'lucide-react'
import { useEffect, useRef } from 'react'

import { Button } from '@/components/ui/button'

export function SignInGate({ configured }: { configured: boolean }) {
  const params = new URLSearchParams(window.location.search)
  const authError = params.get('auth_error')
  const signedOut = params.has('state') || params.has('signed_out')
  const redirected = useRef(false)

  const nextPath = (() => {
    const p = window.location.pathname
    return p && p.startsWith('/') && !p.startsWith('//') ? p : '/'
  })()

  const loginUrl = `/api/auth/login?next=${encodeURIComponent(nextPath)}`

  useEffect(() => {
    if (!configured || authError || signedOut || redirected.current) return
    redirected.current = true
    window.location.assign(loginUrl)
  }, [configured, authError, signedOut, loginUrl])

  return (
    <div className="flex min-h-dvh items-center justify-center bg-bg p-6 text-text">
      <div className="w-full max-w-md rounded-xl border border-border bg-surface p-6 shadow-sm">
        <div className="mb-4 flex items-center gap-2.5">
          <div className="flex size-9 items-center justify-center rounded-lg bg-accent/15 text-accent">
            <BookOpen className="size-5" aria-hidden />
          </div>
          <div>
            <h1 className="text-base font-semibold">Gamebook Studio</h1>
            <p className="text-xs text-muted">Single sign-on via openWeightGym</p>
          </div>
        </div>

        {authError && (
          <div
            role="alert"
            className="mb-4 flex items-start gap-2 rounded-md border border-danger/40 bg-danger/10 p-3 text-xs text-danger"
          >
            <ShieldAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
            <div>
              <div className="font-medium">Sign-in could not be completed</div>
              <div className="mt-0.5 opacity-90">{authError}</div>
            </div>
          </div>
        )}

        {signedOut && !authError && (
          <p className="mb-4 rounded-md border border-border bg-bg px-3 py-2 text-xs text-muted">
            You have been signed out.
          </p>
        )}

        {!configured ? (
          <div className="rounded-md border border-border bg-bg p-3 text-xs text-muted">
            <p className="font-medium text-text">SSO credentials not configured yet</p>
            <p className="mt-1">
              Add <code className="rounded bg-surface px-1 py-0.5">GAMEBOOK_OIDC_CLIENT_ID</code>{' '}
              and{' '}
              <code className="rounded bg-surface px-1 py-0.5">GAMEBOOK_OIDC_CLIENT_SECRET</code> to{' '}
              <code className="rounded bg-surface px-1 py-0.5">.env</code> and restart the
              container.
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            <p className="text-sm text-muted">
              {authError || signedOut
                ? 'Sign in with your openWeightGym account to open your books.'
                : 'Redirecting to openWeightGym sign-in…'}
            </p>
            <Button
              variant="default"
              className="w-full justify-center"
              onClick={() => window.location.assign(loginUrl)}
            >
              <LogIn className="size-4" aria-hidden />
              Sign in with openWeightGym
            </Button>
          </div>
        )}
      </div>
    </div>
  )
}
