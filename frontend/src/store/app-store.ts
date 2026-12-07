import { create } from "zustand";

interface AppState {
  isNavigationOpen: boolean;
  isTourOpen: boolean;
  toggleNavigation: () => void;
  openNavigation: () => void;
  closeNavigation: () => void;
  openTour: () => void;
  closeTour: () => void;
}

export const useAppStore = create<AppState>((set) => ({
  isNavigationOpen: false,
  isTourOpen: false,
  toggleNavigation: () =>
    set((state) => ({ isNavigationOpen: !state.isNavigationOpen })),
  openNavigation: () => set({ isNavigationOpen: true }),
  closeNavigation: () => set({ isNavigationOpen: false }),
  openTour: () => set({ isTourOpen: true }),
  closeTour: () => set({ isTourOpen: false }),
}));
