export async function getHealth() {
  const res = await fetch('/health');
  if (!res.ok) throw new Error('offline');
  return res.json();
}

export async function analyzeFile(blob, filename) {
  const form = new FormData();
  form.append('file', blob, filename);
  const res = await fetch('/analyze', { method: 'POST', body: form });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(typeof data.detail === 'string' ? data.detail : `Something went wrong (${res.status}).`);
  }
  return data;
}

// Resolves to { ok, stl_url, error }.
export async function compileScad(cadCode) {
  const res = await fetch('/compile-scad', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ cad_code: cadCode }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    return { ok: false, error: typeof data.detail === 'string' ? data.detail : 'The code is empty or too long.' };
  }
  return data;
}

// The tested parts library: [{ name, signature, description, kind }].
export async function getParts() {
  const res = await fetch('/parts');
  if (!res.ok) return [];
  return res.json();
}
