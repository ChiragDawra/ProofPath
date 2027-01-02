/** Next.js calls this when any page change begins. components/stalled.tsx listens. */
export function onRouterTransitionStart(url: string) {
  window.dispatchEvent(new CustomEvent("page-change", { detail: url }));
}
