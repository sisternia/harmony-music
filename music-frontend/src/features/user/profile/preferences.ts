import { useSyncExternalStore } from "react";
import type { DifficultyLevel, HandSize } from "@/features/user/studio/api";

export type CoachDefaultMode = "wait" | "flow";
export type CoachDefaultSpeed = 0.75 | 0.85 | 1;
export type LyricsDefaultLang = "auto" | "vi" | "en" | "ja" | "ko";

export type UserPreferences = {
  defaultHandSize: HandSize;
  defaultDifficultyLevel: DifficultyLevel;
  defaultAutoTransposeEasyKey: boolean;
  defaultShowFingering: boolean;
  defaultCoachMode: CoachDefaultMode;
  defaultCoachSpeed: CoachDefaultSpeed;
  defaultLyricsLang: LyricsDefaultLang;
  defaultIsolateVocals: boolean;
  navbarFeedbackEnabled: boolean;
};

export const DEFAULT_USER_PREFERENCES: UserPreferences = {
  defaultHandSize: "medium",
  defaultDifficultyLevel: "beginner",
  defaultAutoTransposeEasyKey: true,
  defaultShowFingering: true,
  defaultCoachMode: "wait",
  defaultCoachSpeed: 1,
  defaultLyricsLang: "auto",
  defaultIsolateVocals: true,
  navbarFeedbackEnabled: true,
};

const STORAGE_KEY = "harmony_auralis_user_preferences";
const LEGACY_HAND_KEY = "harmony_auralis_default_hand_size";
const listeners = new Set<() => void>();

function readInitial(): UserPreferences {
  if (typeof window === "undefined") return DEFAULT_USER_PREFERENCES;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    const parsed = raw ? (JSON.parse(raw) as Partial<UserPreferences>) : {};
    const legacyHand = window.localStorage.getItem(LEGACY_HAND_KEY);
    const hand =
      parsed.defaultHandSize ??
      (legacyHand === "small" || legacyHand === "medium" || legacyHand === "large" ? legacyHand : undefined);

    return {
      defaultHandSize:
        hand === "small" || hand === "medium" || hand === "large"
          ? hand
          : DEFAULT_USER_PREFERENCES.defaultHandSize,
      defaultDifficultyLevel:
        parsed.defaultDifficultyLevel === "beginner" ||
        parsed.defaultDifficultyLevel === "intermediate" ||
        parsed.defaultDifficultyLevel === "concert" ||
        parsed.defaultDifficultyLevel === "vocal_accompaniment"
          ? parsed.defaultDifficultyLevel
          : DEFAULT_USER_PREFERENCES.defaultDifficultyLevel,
      defaultAutoTransposeEasyKey:
        typeof parsed.defaultAutoTransposeEasyKey === "boolean"
          ? parsed.defaultAutoTransposeEasyKey
          : DEFAULT_USER_PREFERENCES.defaultAutoTransposeEasyKey,
      defaultShowFingering:
        typeof parsed.defaultShowFingering === "boolean"
          ? parsed.defaultShowFingering
          : DEFAULT_USER_PREFERENCES.defaultShowFingering,
      defaultCoachMode:
        parsed.defaultCoachMode === "wait" || parsed.defaultCoachMode === "flow"
          ? parsed.defaultCoachMode
          : DEFAULT_USER_PREFERENCES.defaultCoachMode,
      defaultCoachSpeed:
        parsed.defaultCoachSpeed === 0.75 || parsed.defaultCoachSpeed === 0.85 || parsed.defaultCoachSpeed === 1
          ? parsed.defaultCoachSpeed
          : DEFAULT_USER_PREFERENCES.defaultCoachSpeed,
      defaultLyricsLang:
        parsed.defaultLyricsLang === "auto" ||
        parsed.defaultLyricsLang === "vi" ||
        parsed.defaultLyricsLang === "en" ||
        parsed.defaultLyricsLang === "ja" ||
        parsed.defaultLyricsLang === "ko"
          ? parsed.defaultLyricsLang
          : DEFAULT_USER_PREFERENCES.defaultLyricsLang,
      defaultIsolateVocals:
        typeof parsed.defaultIsolateVocals === "boolean"
          ? parsed.defaultIsolateVocals
          : DEFAULT_USER_PREFERENCES.defaultIsolateVocals,
      navbarFeedbackEnabled:
        typeof parsed.navbarFeedbackEnabled === "boolean"
          ? parsed.navbarFeedbackEnabled
          : DEFAULT_USER_PREFERENCES.navbarFeedbackEnabled,
    };
  } catch {
    return DEFAULT_USER_PREFERENCES;
  }
}

let snapshot: UserPreferences = readInitial();

export function loadUserPreferences(): UserPreferences {
  return snapshot;
}

export function updateUserPreferences(patch: Partial<UserPreferences>): UserPreferences {
  snapshot = { ...snapshot, ...patch };
  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(snapshot));
    } catch {
      // ignore quota errors
    }
  }
  for (const l of listeners) l();
  return snapshot;
}

export function resetUserPreferences(): UserPreferences {
  return updateUserPreferences(DEFAULT_USER_PREFERENCES);
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

export function useUserPreferences(): [UserPreferences, (patch: Partial<UserPreferences>) => void] {
  const prefs = useSyncExternalStore(subscribe, loadUserPreferences, () => DEFAULT_USER_PREFERENCES);
  return [prefs, updateUserPreferences];
}

