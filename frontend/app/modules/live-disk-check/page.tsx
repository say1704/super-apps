"use client";

import { useEffect, useMemo, useState } from 'react';
import { apiRequest } from '@/lib/auth';
import { groupServersBySubnet } from '@/lib/subnet';
import { useToast } from '@/components/toast';

// Real-time disk spot-check (live `df -hT` over SSH). Zero-trust: credentials are
// typed each time and never stored. Ephemeral: results are shown only, nothing is
// written to the capacity history. Host list is sourced from Server Capacity.

const HIGHLIGHTS = ['/', '/usr/local/syb', '/home'];

interface Partition {
  filesystem: string;
  fstype: string;
  size: string;
  used: string;
  avail: string;
  use_pct: number;
  mount_point: string;
}

interface HostResult {
  host: string;
  ok: boolean;
  error: string | null;
  highlights: Record<string, number | null>;
  partitions: Partition[];
}

interface ServerRow {
  ip_address?: string | null;
  hostname?: string | null;
  status?: string | null;
  disk_root_pct?: number | null;
  disk_usr_local_syb_pct?: number | null;
  tanggal?: string | null;
}

function targetOf(s: ServerRow): string {
  return (s.ip_address && s.ip_address !== '-' ? s.ip_address : s.hostname) || '';
}

function pctColor(pct: number | null | undefined): string {
  if (pct == null) return 'bg-gray-400';
  if (pct >= 90) return 'bg-red-600';
  if (pct >= 80) return 'bg-amber-500';
  return 'bg-emerald-600';
}

function pctText(pct: number | null | undefined): string {
  if (pct == null) return 'text-gray-500 dark:text-gray-400';
  if (pct >= 90) return 'text-red-600 dark:text-red-400';
  if (pct >= 80) return 'text-amber-600 dark:text-amber-400';
  return 'text-emerald-600 dark:text-emerald-400';
}

function DiskBar({ label, pct }: { label: string; pct: number | null | undefined }) {
  return (
    <div className="flex items-center gap-3">
      <code className="text-xs w-40 shrink-0 text-gray-700 dark:text-gray-300">{label}</code>
      <div className="flex-1 h-2.5 rounded bg-gray-200 dark:bg-gray-700 overflow-hidden">
        <div className={`h-full transition-all ${pctColor(pct)}`} style={{ width: `${pct == null ? 0 : Math.min(pct, 100)}%` }} />
      </div>
      <span className={`text-sm font-semibold w-14 text-right tabular-nums ${pctText(pct)}`}>
        {pct == null ? 'n/a' : `${pct}%`}
      </span>
    </div>
  );
}

export default function LiveDiskCheckModule() {
  const toast = useToast();

  const [servers, setServers] = useState<ServerRow[]>([]);
  const [loadingServers, setLoadingServers] = useState(true);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [manualIps, setManualIps] = useState('');

  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [privateKey, setPrivateKey] = useState('');
  const [authMode, setAuthMode] = useState<'password' | 'key'>('password');
  const [port, setPort] = useState(22);

  const [scanning, setScanning] = useState(false);
  const [results, setResults] = useState<HostResult[] | null>(null);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  // Load host inventory from Server Capacity (distinct hosts already monitored).
  useEffect(() => {
    (async () => {
      try {
        const res = await apiRequest('/api/capacity-planning/servers?page=1&page_size=100');
        setServers(Array.isArray(res?.data) ? res.data : []);
      } catch (e: any) {
        toast.error(e?.message || 'Gagal memuat daftar server');
      } finally {
        setLoadingServers(false);
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const groups = useMemo(
    () => groupServersBySubnet(servers.filter((s) => targetOf(s))),
    [servers]
  );

  const manualList = useMemo(
    () => manualIps.split(/[\s,]+/).map((x) => x.trim()).filter(Boolean),
    [manualIps]
  );

  const finalTargets = useMemo(() => {
    const set = new Set<string>(selected);
    manualList.forEach((ip) => set.add(ip));
    return Array.from(set);
  }, [selected, manualList]);

  const toggle = (target: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(target)) next.delete(target); else next.add(target);
      return next;
    });
  };

  const toggleGroup = (targets: string[], allSelected: boolean) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (allSelected) targets.forEach((t) => next.delete(t));
      else targets.forEach((t) => next.add(t));
      return next;
    });
  };

  const toggleExpand = (host: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(host)) next.delete(host); else next.add(host);
      return next;
    });
  };

  const runCheck = async () => {
    if (finalTargets.length === 0) { toast.error('Pilih minimal satu IP/server'); return; }
    if (!username.trim()) { toast.error('Isi username SSH'); return; }
    if (authMode === 'password' && !password) { toast.error('Isi password SSH'); return; }
    if (authMode === 'key' && !privateKey.trim()) { toast.error('Tempel private key SSH'); return; }

    setScanning(true);
    setResults(null);
    try {
      const body = {
        servers: finalTargets,
        username: username.trim(),
        password: authMode === 'password' ? password : null,
        private_key: authMode === 'key' ? privateKey : null,
        port,
        auth_mode: username.trim() === 'root' ? 'root' : 'sudo',
      };
      const res = await apiRequest('/api/capacity-planning/live-disk-scan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const rows: HostResult[] = Array.isArray(res?.results) ? res.results : [];
      setResults(rows);
      const ok = res?.ok_count ?? rows.filter((r) => r.ok).length;
      if (ok === rows.length) toast.success(`Selesai: ${ok}/${rows.length} server OK`);
      else toast.warning(`Selesai: ${ok}/${rows.length} server OK, sisanya gagal`);
    } catch (e: any) {
      toast.error(e?.message || 'Gagal menjalankan cek disk');
    } finally {
      setScanning(false);
    }
  };

  return (
    <div className="space-y-4 mb-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 dark:text-white">💽 Cek Disk Real-time</h1>
        <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">
          Jalankan <code>df -hT</code> langsung via SSH untuk melihat penggunaan disk <b>saat ini</b>
          (<code>/</code>, <code>/usr/local/syb</code>, <code>/home</code>, dan partisi lain). Zero-trust —
          kredensial tidak disimpan. Hasil hanya ditampilkan, tidak mengubah data capacity harian.
        </p>
      </div>

      {/* Credentials — zero-trust, not stored */}
      <div className="p-4 rounded-lg shadow bg-white dark:bg-gray-800">
        <h3 className="text-base font-bold mb-3 text-gray-900 dark:text-white">🔐 Kredensial SSH (tidak disimpan)</h3>
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          <input className="px-3 py-2 border rounded-lg bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-900 dark:text-white"
            placeholder="Username (mis. root / test)" value={username} onChange={(e) => setUsername(e.target.value)} />
          <select className="px-3 py-2 border rounded-lg bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-900 dark:text-white"
            value={authMode} onChange={(e) => setAuthMode(e.target.value as 'password' | 'key')}>
            <option value="password">Password</option>
            <option value="key">Private Key</option>
          </select>
          {authMode === 'password' ? (
            <input type="password" className="px-3 py-2 border rounded-lg bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-900 dark:text-white"
              placeholder="Password" value={password} onChange={(e) => setPassword(e.target.value)} />
          ) : (
            <div className="md:col-span-1 text-xs text-gray-500 dark:text-gray-400 self-center">Isi private key di bawah ↓</div>
          )}
          <input type="number" className="px-3 py-2 border rounded-lg bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-900 dark:text-white"
            placeholder="Port" value={port} onChange={(e) => setPort(Number(e.target.value) || 22)} />
        </div>
        {authMode === 'key' && (
          <textarea className="mt-3 w-full px-3 py-2 border rounded-lg bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-900 dark:text-white font-mono text-xs"
            rows={4} placeholder="-----BEGIN OPENSSH PRIVATE KEY-----" value={privateKey} onChange={(e) => setPrivateKey(e.target.value)} />
        )}
      </div>

      {/* Target picker — from Server Capacity inventory + optional manual IPs */}
      <div className="p-4 rounded-lg shadow bg-white dark:bg-gray-800">
        <div className="flex items-center justify-between mb-3">
          <h3 className="text-base font-bold text-gray-900 dark:text-white">🖥️ Pilih Server ({selected.size} dipilih)</h3>
          <span className="text-xs text-gray-500 dark:text-gray-400">Sumber: Server Capacity Monitoring</span>
        </div>

        {loadingServers ? (
          <div className="text-sm text-gray-500 dark:text-gray-400">Memuat daftar server…</div>
        ) : groups.length === 0 ? (
          <div className="text-sm text-gray-500 dark:text-gray-400">Belum ada server di inventaris. Gunakan kolom IP manual di bawah.</div>
        ) : (
          <div className="space-y-3 max-h-80 overflow-y-auto pr-1">
            {groups.map((g) => {
              const targets = g.servers.map(targetOf).filter(Boolean);
              const allSel = targets.length > 0 && targets.every((t) => selected.has(t));
              return (
                <div key={g.subnet}>
                  <label className="flex items-center gap-2 text-xs font-semibold text-gray-600 dark:text-gray-300 mb-1 cursor-pointer">
                    <input type="checkbox" checked={allSel} onChange={() => toggleGroup(targets, allSel)} />
                    {g.subnet} <span className="font-normal text-gray-400">({targets.length})</span>
                  </label>
                  <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-1 pl-5">
                    {g.servers.map((s) => {
                      const t = targetOf(s);
                      return (
                        <label key={t} className="flex items-center gap-2 text-sm text-gray-800 dark:text-gray-200 cursor-pointer truncate">
                          <input type="checkbox" checked={selected.has(t)} onChange={() => toggle(t)} />
                          <span className="truncate" title={`${t}${s.hostname ? ` (${s.hostname})` : ''}`}>{t}</span>
                        </label>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        )}

        <div className="mt-3">
          <label className="text-xs text-gray-500 dark:text-gray-400">IP tambahan (opsional, pisah koma/baris)</label>
          <textarea className="mt-1 w-full px-3 py-2 border rounded-lg bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-900 dark:text-white text-sm"
            rows={2} placeholder="11.11.11.23, 10.20.100.18" value={manualIps} onChange={(e) => setManualIps(e.target.value)} />
        </div>

        <div className="mt-3 flex items-center gap-3">
          <button onClick={runCheck} disabled={scanning}
            className="px-4 py-2 rounded-lg bg-blue-600 text-white hover:bg-blue-700 text-sm disabled:opacity-50">
            {scanning ? 'Mengecek…' : `🔍 Cek Terpilih (${finalTargets.length})`}</button>
          {selected.size > 0 && (
            <button onClick={() => setSelected(new Set())} disabled={scanning}
              className="px-3 py-2 rounded-lg border border-gray-300 dark:border-gray-600 text-gray-600 dark:text-gray-300 text-sm disabled:opacity-50">
              Kosongkan pilihan</button>
          )}
        </div>
      </div>

      {/* Results */}
      {results && (
        <div className="space-y-3">
          {results.length === 0 && (
            <div className="text-sm text-gray-500 dark:text-gray-400">Tidak ada hasil.</div>
          )}
          {results.map((r) => {
            const others = r.partitions.filter((p) => !HIGHLIGHTS.includes(p.mount_point));
            const isOpen = expanded.has(r.host);
            return (
              <div key={r.host} className="p-4 rounded-lg shadow bg-white dark:bg-gray-800">
                <div className="flex items-center justify-between mb-3">
                  <h4 className="font-bold text-gray-900 dark:text-white font-mono text-sm">{r.host}</h4>
                  <span className={`text-xs px-2 py-0.5 rounded-full ${r.ok
                    ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300'
                    : 'bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300'}`}>
                    {r.ok ? 'OK' : 'Gagal'}</span>
                </div>

                {r.ok ? (
                  <>
                    <div className="space-y-2">
                      {HIGHLIGHTS.map((m) => (
                        <DiskBar key={m} label={m} pct={r.highlights?.[m]} />
                      ))}
                    </div>
                    {others.length > 0 && (
                      <div className="mt-3">
                        <button onClick={() => toggleExpand(r.host)}
                          className="text-xs text-blue-600 dark:text-blue-400 hover:underline">
                          {isOpen ? '▾ Sembunyikan' : '▸ Partisi lain'} ({others.length})</button>
                        {isOpen && (
                          <div className="mt-2 space-y-2 pl-1">
                            {others.map((p) => (
                              <div key={p.mount_point}>
                                <DiskBar label={p.mount_point} pct={p.use_pct} />
                                <div className="text-[11px] text-gray-400 pl-40">
                                  {p.fstype} · {p.used}/{p.size} (sisa {p.avail}) · {p.filesystem}
                                </div>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </>
                ) : (
                  <div className="text-sm text-red-600 dark:text-red-400">{r.error || 'Gagal terhubung'}</div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
