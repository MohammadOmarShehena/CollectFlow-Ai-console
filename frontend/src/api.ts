export interface Persona {
  id: string;
  role: 'ops_reporter' | 'product_manager' | 'engineer' | 'compliance_admin';
  label: string;
}

export const PERSONAS: Persona[] = [
  { id: 'ops_asha', role: 'ops_reporter', label: 'Asha (Ops Reporter)' },
  { id: 'pm_vikram', role: 'product_manager', label: 'Vikram (Product Manager)' },
  { id: 'head_neha', role: 'product_manager', label: 'Neha (Collections Head)' },
  { id: 'eng_rohan', role: 'engineer', label: 'Rohan (Engineer)' },
  { id: 'admin_meera', role: 'compliance_admin', label: 'Meera (Compliance Admin)' },
];

export async function apiFetch<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json', ...(options?.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(body.detail || `HTTP ${res.status}`);
  }
  return res.json();
}
