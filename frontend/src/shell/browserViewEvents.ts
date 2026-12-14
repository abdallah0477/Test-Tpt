// Lets a feature open the live browser view (BrowserView keeps its own open state).
export const OPEN_BROWSER_VIEW = 'wta:open-browser-view'

/** Expands the live browser view, e.g. when a run starts. */
export function openBrowserView() {
  window.dispatchEvent(new Event(OPEN_BROWSER_VIEW))
}
