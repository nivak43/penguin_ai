import type { AssistantAction } from "./index";

export interface WidgetOptions {
  /** Your backend route made with createAssistantHandler / createFetchHandler. Default "/api/assistant" */
  endpoint?: string;
  /** Header title. Default "Penguin assistant" */
  title?: string;
  /** Logo on the button and header (URL or data: URI). Default: the Penguin AI logo */
  logo?: string;
  /** Ask the visitor which AI to use. Default true; false uses the default AI without asking */
  askProvider?: boolean;
  /** Only offer these AIs (ids such as "gemini", "claude", "openai", "llama") */
  providers?: string[];
  /** Start with this AI instead of asking (the visitor can still switch) */
  defaultProvider?: string;
  /** Heading of the "choose your AI" screen. Default "Choose your AI" */
  pickerTitle?: string;
  /**
   * Steps shown when a visitor connects their own account to an AI that needs one (needsKey).
   * Built-in guides exist for gemini, openai and claude; override or add others here.
   */
  /** Where the button sits, in px from the bottom-right corner (default 24, 24) */
  offset?: { bottom?: number; right?: number };
  keyGuides?: Record<string, { console: string; url?: string; steps: string[] }>;
  /** Called when the visitor picks or changes the AI */
  onProviderChange?: (providerId: string) => void;
  greeting?: string;
  placeholder?: string;
  /** Button and header colour. Default red "#e3262b" */
  accentColor?: string;
  /** Where to add the widget. Default document.body */
  container?: HTMLElement;
  /** Extra request headers, e.g. your CSRF token or Authorization */
  headers?: () => Record<string, string>;
  /**
   * Called for every action. Return true when you handled it (e.g. a "navigate" with your
   * router). start_mission / stop_mission only arrive here after the visitor confirms.
   */
  onAction?: (action: AssistantAction) => boolean | void;
  /** How to ask before start/stop mission. Default window.confirm */
  confirm?: (text: string, action: AssistantAction) => boolean;
  /** How "navigate" changes page when onAction doesn't handle it. Default location.assign */
  navigate?: (path: string) => void;
}

export interface AssistantWidget {
  open(): void;
  close(): void;
  ask(text: string): void;
  /** Switch AI from your own UI; returns false if that AI isn't offered */
  chooseProvider(providerId: string): boolean;
  /** The AI currently chosen, or null before the visitor picks one */
  getProvider(): string | null;
  destroy(): void;
}

export declare function mountAssistant(options?: WidgetOptions): AssistantWidget;
