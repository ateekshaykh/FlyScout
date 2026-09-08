import { useEffect } from "react"

/** Every route showed the same static "FlyScout" tab title (set once in
 * index.html, never updated) - a real product distinguishes Dashboard from
 * Login from a 404 in the tab/history, especially useful with several tabs
 * open at once. Every route calls this with its own title (including
 * Landing), so there's no need to restore a "previous" value on unmount -
 * whichever page mounts next always sets its own fresh title anyway. */
export function useDocumentTitle(title: string): void {
  useEffect(() => {
    document.title = title
  }, [title])
}
