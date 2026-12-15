import { SessionProvider } from '@jpkell/auth-client'
import { ThemeProvider, ToastProvider, TooltipProvider } from '@jpkell/ui'
import { type QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { type ReactNode, useState } from 'react'

import { makeQueryClient } from './queryClient'

export function Providers({ children, client }: { children: ReactNode; client?: QueryClient }) {
  const [queryClient] = useState(() => client ?? makeQueryClient())
  return (
    <ThemeProvider app="gamebook" defaultDensity="compact">
      <SessionProvider required={import.meta.env.MODE !== 'test'}>
        <QueryClientProvider client={queryClient}>
          <TooltipProvider>
            <ToastProvider>{children}</ToastProvider>
          </TooltipProvider>
        </QueryClientProvider>
      </SessionProvider>
    </ThemeProvider>
  )
}
