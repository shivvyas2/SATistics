'use client'

import { useCallback, useEffect, useState } from 'react'
import { SESSION_ENDED_EVENT, apiClient } from '@/lib/api/client'
import type { Profile } from '@/lib/profile'

export interface Account {
  user: { id: string; email: string } | null
  profile: Profile | null
}

// Shared across pages so moving around the app doesn't refetch the account
let cached: Account | null = null
let inflight: Promise<Account> | null = null
const listeners = new Set<(a: Account) => void>()

// Both requests start together: waiting for the user before asking for the profile cost a full round trip
async function loadAccount(): Promise<Account> {
  const [user, profile] = await Promise.all([
    apiClient.getCurrentUser().catch(() => null) as Promise<Account['user']>,
    apiClient.getProfile().catch(() => null),
  ])
  if (!user) return { user: null, profile: null }
  if (!profile) console.error('Could not load profile')
  return { user, profile }
}

export function setCachedProfile(profile: Profile | null) {
  if (!cached) return
  cached = { ...cached, profile }
  listeners.forEach((fn) => fn(cached!))
}

export function clearAccountCache() {
  cached = null
  inflight = null
}

// A session that ends while the app is open leaves no account to show
if (typeof window !== 'undefined') {
  window.addEventListener(SESSION_ENDED_EVENT, clearAccountCache)
}

export function useAccount() {
  const [account, setAccount] = useState<Account | null>(cached)

  useEffect(() => {
    listeners.add(setAccount)
    if (!cached) {
      inflight ??= loadAccount()
      inflight.then((a) => {
        cached = a
        listeners.forEach((fn) => fn(a))
      })
    }
    return () => {
      listeners.delete(setAccount)
    }
  }, [])

  const updateProfile = useCallback((profile: Profile) => setCachedProfile(profile), [])

  return { account, loading: account === null, updateProfile }
}
