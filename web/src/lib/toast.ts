import { useToast } from '@jpkell/ui'
import { useEffect } from 'react'

type ToastFn = ReturnType<typeof useToast>
type ToastOpts = { action?: { label: string; onClick: () => void } }

let sink: ToastFn | null = null

/** Mount once inside <ToastProvider> so non-component callers (e.g. MutationCache) can show toasts. */
export function useRegisterToastSink(): void {
  const push = useToast()
  useEffect(() => {
    sink = push
    return () => {
      if (sink === push) sink = null
    }
  }, [push])
}

export function toast(title: string, opts?: ToastOpts): void {
  sink?.({ tone: 'info', title, action: opts?.action })
}

toast.error = (title: string, opts?: ToastOpts): void => {
  sink?.({ tone: 'danger', title, action: opts?.action })
}

toast.success = (title: string, opts?: ToastOpts): void => {
  sink?.({ tone: 'success', title, action: opts?.action })
}
