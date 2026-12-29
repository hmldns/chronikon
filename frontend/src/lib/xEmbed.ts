/** X's official widgets library. No oEmbed HTML injection, credentials or API proxy. */
export interface XWidgets {
  createTweet(id: string, target: HTMLElement, options: Record<string, unknown>): Promise<HTMLElement | undefined>;
}
declare global {
  interface Window { twttr?: { widgets?: XWidgets; ready?: (fn: () => void) => void } }
}

export function xPostReference(value: unknown): { id: string; href: string } | null {
  if (typeof value !== "string") return null;
  if (/^\d{1,25}$/.test(value)) return { id: value, href: `https://x.com/i/web/status/${value}` };
  try {
    const url = new URL(value);
    if (url.protocol !== "https:" || url.username || url.password || url.port ||
      !["x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"].includes(url.hostname)) return null;
    const match = url.pathname.match(/^(\/(?:[A-Za-z0-9_]+|i\/(?:web|wrap))\/status\/(\d{1,25}))(?:\/(?:photo|video)\/\d+)?\/?$/);
    return match ? { id: match[2], href: `https://x.com${match[1]}` } : null;
  } catch { return null; }
}

let loading: Promise<XWidgets> | null = null;
export function loadXWidgets(): Promise<XWidgets> {
  if (window.twttr?.widgets) return Promise.resolve(window.twttr.widgets);
  if (loading) return loading;
  loading = new Promise<XWidgets>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "https://platform.twitter.com/widgets.js";
    script.async = true;
    script.referrerPolicy = "no-referrer";
    const timer = window.setTimeout(fail, 12000);
    function fail() {
      clearTimeout(timer);
      script.remove();
      loading = null;
      reject(new Error("X embed library unavailable"));
    }
    function ready() {
      if (!window.twttr?.widgets) return fail();
      clearTimeout(timer);
      resolve(window.twttr.widgets);
    }
    script.onerror = fail;
    script.onload = () => window.twttr?.widgets ? ready() : window.twttr?.ready ? window.twttr.ready(ready) : fail();
    document.head.append(script);
  });
  return loading;
}
