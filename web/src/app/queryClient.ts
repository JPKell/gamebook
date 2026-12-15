import { MutationCache, QueryCache, QueryClient } from '@tanstack/react-query'
import { toast } from '@/lib/toast'

import { ApiError } from '@/api/client'
import { qk } from '@/api/keys'

function describe(error: unknown): string {
  if (error instanceof ApiError) return error.message
  if (error instanceof Error) return error.message
  return 'Something went wrong'
}

export function makeQueryClient(): QueryClient {
  let client: QueryClient
  const handleUnauthorized = (error: unknown) => {
    if (error instanceof ApiError && error.status === 401) {
      void client.invalidateQueries({ queryKey: qk.authMe })
      return true
    }
    return false
  }
  client = new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 5_000,
        refetchOnWindowFocus: false,
        retry: (count, error) => !(error instanceof ApiError && error.status === 401) && count < 3,
      },
    },
    queryCache: new QueryCache({
      onError: (error) => {
        handleUnauthorized(error)
      },
    }),
    mutationCache: new MutationCache({
      onError: (error, _vars, _ctx, mutation) => {
        if (handleUnauthorized(error)) return
        if (mutation.meta?.silent) return
        toast.error(describe(error))
      },
    }),
  })
  return client
}
