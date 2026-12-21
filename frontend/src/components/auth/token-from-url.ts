/** Reads `?token=` from the address bar and removes it at once, so it does not sit in the history,
 * a copied URL or a Referer header. Returns null when there is none. */
export function takeTokenFromUrl(): string | null {
  const url = new URL(window.location.href);
  const token = url.searchParams.get("token");
  if (url.searchParams.has("token")) {
    url.searchParams.delete("token");
    window.history.replaceState(null, "", url.pathname + url.search + url.hash);
  }
  return token && token.trim() ? token.trim() : null;
}
