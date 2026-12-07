import { create } from "zustand";
import type { UserProfile } from "../types/auth";

interface AuthState {
  user: UserProfile | null;
  initialized: boolean;
  setUser: (user: UserProfile | null) => void;
  setInitialized: (initialized: boolean) => void;
  clear: () => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  initialized: false,
  setUser: (user) => set({ user }),
  setInitialized: (initialized) => set({ initialized }),
  clear: () => set({ user: null, initialized: true }),
}));
