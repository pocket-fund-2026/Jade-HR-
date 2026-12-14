// Retry a request on the failures that are temporary: no answer at all, or 502/503/504 (database switching, gateway blip).
// 4xx answers (bad input, no permission) are real and are never retried. Waits 1.5s, then 4s, then gives up.
export async function withRetry(fn, tries = 3) {
  let last;
  for (let i = 0; i < tries; i++) {
    try { return await fn(); } catch (err) {
      last = err;
      const s = err?.response?.status;
      const temporary = !err?.response || s === 502 || s === 503 || s === 504;
      if (!temporary || i === tries - 1) break;
      await new Promise((r) => setTimeout(r, i === 0 ? 1500 : 4000));
    }
  }
  throw last;
}

export function friendlyError(err, fallback) {
  const s = err?.response?.status;
  if (!err?.response || s === 502 || s === 503 || s === 504) {
    return "The HR system is briefly unavailable. Nothing was lost: your details are still on this screen, so try again in a minute.";
  }
  return err.response?.data?.detail || err.message || fallback;
}
