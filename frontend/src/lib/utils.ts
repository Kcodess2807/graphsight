import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

// shortcut hints: ⌘ on Apple devices, Ctrl everywhere else
export const MOD_KEY = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl+";

// the page also ships in the local viewer, which must not call out
export const ON_THIS_MACHINE = /^(localhost|127\.0\.0\.1)$/.test(window.location.hostname);
