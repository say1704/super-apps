"use client";

import { useMemo, useState } from 'react';
import { apiRequest } from '@/lib/auth';
import { useToast } from '@/components/toast';

// File Check — stateless metadata reconciliation. Paste two `ls -lah` (or NetBackup
// catalog) outputs, compare, view MATCH / MISMATCH / MISSING on screen. Nothing saved.

type Mode = 'auto' | 'ls' | 'netbackup';

interface FileMetadata {
  filename: string; relative_path: string; size: string; timestamp: string;
  permission: string; owner: string; group: string;
  backup_id?: string; backup_date?: string; type?: string; schedule?: string;
  policy?: string; media_id?: string; copy_number?: string; expiration?: string;
  extra_columns?: string[];
}
interface DiffDetail { field: string; source_a: string; source_b: string; }
interface CheckResult {
  id: number; session_id: number; filename: string; relative_path: string;
  status: 'MATCH' | 'MISMATCH' | 'MISSING_IN_A' | 'MISSING_IN_B'; severity: string;
  source_a_data: FileMetadata | null; source_b_data: FileMetadata | null; diff_detail: DiffDetail[];
}
interface CompareResponse {
  session_id: number; duration_ms: number; total_files: number;
  match_count: number; mismatch_count: number; missing_in_a_count: number; missing_in_b_count: number;
  results: CheckResult[]; detected_format: string;
  unparsed_a: string[]; unparsed_b: string[]; format_warning: string | null;
}

type FieldDef = { key: keyof FileMetadata; label: string; cfg: string };
const LS_FIELDS: FieldDef[] = [
  { key: 'size', label: 'Size', cfg: 'compare_size' },
  { key: 'timestamp', label: 'Timestamp', cfg: 'compare_timestamp' },
  { key: 'permission', label: 'Permission', cfg: 'compare_permission' },
  { key: 'owner', label: 'Owner', cfg: 'compare_owner' },
  { key: 'group', label: 'Group', cfg: 'compare_group' },
];
const NETBACKUP_FIELDS: FieldDef[] = [
  { key: 'backup_date', label: 'Backup Date', cfg: 'compare_backup_date' },
  { key: 'type', label: 'Type', cfg: 'compare_type' },
  { key: 'schedule', label: 'Schedule', cfg: 'compare_schedule' },
  { key: 'policy', label: 'Policy', cfg: 'compare_policy' },
  { key: 'media_id', label: 'Media ID', cfg: 'compare_media_id' },
  { key: 'copy_number', label: 'Copy Number', cfg: 'compare_copy_number' },
  { key: 'expiration', label: 'Expiration', cfg: 'compare_expiration' },
  { key: 'extra_columns', label: 'Other columns', cfg: 'compare_extra_columns' },
];

const STATUS_META: Record<string, { label: string; cls: string }> = {
  MATCH: { label: 'Match', cls: 'text-emerald-600 dark:text-emerald-400' },
  MISMATCH: { label: 'Mismatch', cls: 'text-amber-600 dark:text-amber-400' },
  MISSING_IN_A: { label: 'Hanya di B', cls: 'text-blue-600 dark:text-blue-400' },
  MISSING_IN_B: { label: 'Hanya di A', cls: 'text-red-600 dark:text-red-400' },
};

function defaultConfig(mode: Mode): Record<string, any> {
  const base: Record<string, any> = {
    mode,
    compare_size: false, compare_timestamp: false, compare_permission: false,
    compare_owner: false, compare_group: false,
    compare_backup_date: false, compare_type: false, compare_schedule: false,
    compare_policy: false, compare_media_id: false, compare_copy_number: false,
    compare_expiration: false, compare_extra_columns: false,
  };
  if (mode === 'netbackup') base.compare_backup_date = true;
  else base.compare_size = true; // ls / auto default
  return base;
}

function cellValue(md: FileMetadata | null, key: keyof FileMetadata): string {
  if (!md) return '—';
  const v = md[key];
  if (Array.isArray(v)) return v.join(' | ') || '—';
  return (v as string) ?? '—';
}

export default function FileCheckModule() {
  const toast = useToast();

  const [mode, setMode] = useState<Mode>('auto');
  const [a, setA] = useState({ name: '', path: '', raw: '' });
  const [b, setB] = useState({ name: '', path: '', raw: '' });
  const [config, setConfig] = useState<Record<string, any>>(() => defaultConfig('auto'));
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<CompareResponse | null>(null);

  // Field set shown in the config panel: NetBackup only when explicitly chosen.
  const panelFormat: 'ls' | 'netbackup' = mode === 'netbackup' ? 'netbackup' : 'ls';
  const panelFields = panelFormat === 'netbackup' ? NETBACKUP_FIELDS : LS_FIELDS;

  const changeMode = (m: Mode) => { setMode(m); setConfig(defaultConfig(m)); };
  const clearAll = () => {
    setA({ name: '', path: '', raw: '' });
    setB({ name: '', path: '', raw: '' });
    setResult(null);
    toast.info('Dibersihkan');
  };
  const toggleField = (cfg: string) => setConfig((c) => ({ ...c, [cfg]: !c[cfg] }));
  const allOn = panelFields.every((f) => config[f.cfg]);
  const toggleAll = () => {
    setConfig((c) => {
      const next = { ...c };
      panelFields.forEach((f) => { next[f.cfg] = !allOn; });
      return next;
    });
  };

  const runCompare = async () => {
    if (!a.raw.trim() || !b.raw.trim()) { toast.error('Tempel output di Source A dan Source B'); return; }
    setLoading(true);
    setResult(null);
    try {
      const body = {
        source_a_name: a.name, source_a_path: a.path, source_a_raw: a.raw,
        source_b_name: b.name, source_b_path: b.path, source_b_raw: b.raw,
        config: { ...config, mode },
      };
      const res: CompareResponse = await apiRequest('/api/filecheck/compare', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      setResult(res);
      const issues = res.mismatch_count + res.missing_in_a_count + res.missing_in_b_count;
      if (issues === 0) toast.success(`Semua cocok: ${res.match_count}/${res.total_files} file`);
      else toast.warning(`${issues} masalah ditemukan dari ${res.total_files} file`);
    } catch (e: any) {
      toast.error(e?.message || 'Gagal membandingkan');
    } finally {
      setLoading(false);
    }
  };

  // Which per-field tables to render = enabled fields in the DETECTED format.
  const resultFormat: 'ls' | 'netbackup' = result?.detected_format === 'netbackup' ? 'netbackup' : 'ls';
  const activeFields = useMemo(
    () => (resultFormat === 'netbackup' ? NETBACKUP_FIELDS : LS_FIELDS).filter((f) => config[f.cfg]),
    [resultFormat, config]
  );
  const identityLabel = resultFormat === 'netbackup' ? 'Backup ID' : 'Nama File';

  const nameA = a.name.trim() || 'Source A';
  const nameB = b.name.trim() || 'Source B';
  const hasWarnings = result && (result.unparsed_a.length > 0 || result.unparsed_b.length > 0 || !!result.format_warning);

  return (
    <div className="space-y-4 mb-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 dark:text-white">🗂️ File Check</h1>
        <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">
          Bandingkan metadata file dari dua sumber. Tempel output <code>ls -lah</code> (atau katalog NetBackup)
          dari Server A &amp; B → lihat MATCH / MISMATCH / file yang hilang. Tanpa SSH, tanpa simpan — murni bandingkan.
        </p>
      </div>

      {/* Format selector */}
      <div className="p-4 rounded-lg shadow bg-white dark:bg-gray-800 flex flex-wrap items-center gap-3">
        <span className="text-sm font-semibold text-gray-700 dark:text-gray-200">Format</span>
        <select value={mode} onChange={(e) => changeMode(e.target.value as Mode)}
          className="px-3 py-2 border rounded-lg bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-900 dark:text-white text-sm">
          <option value="auto">Auto-detect</option>
          <option value="ls">Filesystem (ls -lah)</option>
          <option value="netbackup">NetBackup Catalog</option>
        </select>
        {result && (
          <span className="text-xs px-2 py-0.5 rounded-full bg-gray-100 text-gray-700 dark:bg-gray-700 dark:text-gray-200">
            Terdeteksi: {result.detected_format === 'netbackup' ? 'NetBackup Catalog' : 'Filesystem (ls)'}
          </span>
        )}
      </div>

      {/* Two source inputs */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {[{ side: 'A', st: a, set: setA, accent: 'text-emerald-600 dark:text-emerald-400' },
          { side: 'B', st: b, set: setB, accent: 'text-blue-600 dark:text-blue-400' }].map(({ side, st, set, accent }) => (
          <div key={side} className="p-4 rounded-lg shadow bg-white dark:bg-gray-800">
            <h3 className={`text-base font-bold mb-3 ${accent}`}>Source {side}</h3>
            <div className="grid grid-cols-2 gap-2 mb-2">
              <input className="px-3 py-2 border rounded-lg bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-900 dark:text-white text-sm"
                placeholder="Nama server" value={st.name} onChange={(e) => set({ ...st, name: e.target.value })} />
              <input className="px-3 py-2 border rounded-lg bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-900 dark:text-white text-sm"
                placeholder={mode === 'netbackup' ? 'Policy / Client' : 'Path sumber'} value={st.path} onChange={(e) => set({ ...st, path: e.target.value })} />
            </div>
            <textarea className="w-full px-3 py-2 border rounded-lg bg-white dark:bg-gray-700 border-gray-300 dark:border-gray-600 text-gray-900 dark:text-white font-mono text-xs"
              rows={12} placeholder={mode === 'netbackup' ? 'Tempel output katalog NetBackup…' : 'Tempel output: ls -lah /path'}
              value={st.raw} onChange={(e) => set({ ...st, raw: e.target.value })} />
          </div>
        ))}
      </div>

      {/* Config + execute */}
      <div className="p-4 rounded-lg shadow bg-white dark:bg-gray-800">
        <div className="flex items-center justify-between mb-2">
          <h3 className="text-base font-bold text-gray-900 dark:text-white">Field yang dibandingkan</h3>
          <button onClick={toggleAll} className="text-xs text-blue-600 dark:text-blue-400 hover:underline">
            {allOn ? 'Kosongkan' : 'Pilih semua'}</button>
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-x-4 gap-y-1">
          {panelFields.map((f) => (
            <label key={f.cfg} className="flex items-center gap-2 text-sm text-gray-800 dark:text-gray-200 cursor-pointer">
              <input type="checkbox" checked={!!config[f.cfg]} onChange={() => toggleField(f.cfg)} />
              {f.label}
            </label>
          ))}
        </div>
        <p className="text-[11px] text-gray-400 mt-2">
          {panelFormat === 'netbackup' ? 'Backup ID' : 'Nama file'} selalu jadi kunci pencocokan (tak perlu dicentang).
        </p>

        {/* Action bar */}
        <div className="mt-4 pt-3 border-t border-gray-200 dark:border-gray-700 flex flex-col sm:flex-row sm:items-center gap-3">
          {result && <span className="text-xs text-gray-400 order-last sm:order-none sm:mr-auto">✓ selesai dalam {result.duration_ms} ms</span>}
          <div className={`flex items-center gap-2 ${result ? '' : 'sm:ml-auto'}`}>
            <button onClick={clearAll} disabled={loading}
              className="px-4 py-2.5 rounded-lg border border-gray-300 dark:border-gray-600 text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-700 text-sm disabled:opacity-50">
              🧹 Clear</button>
            <button onClick={runCompare} disabled={loading}
              className="px-7 py-2.5 rounded-lg bg-blue-600 text-white hover:bg-blue-700 text-sm font-semibold shadow-sm disabled:opacity-50">
              {loading ? 'Comparing…' : '▶ Compare'}</button>
          </div>
        </div>
      </div>

      {/* Results */}
      {result && (
        <div className="space-y-4">
          {/* Stat cards */}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
            {[
              { label: 'Total File', value: result.total_files, cls: 'text-gray-900 dark:text-white' },
              { label: 'Match', value: result.match_count, cls: 'text-emerald-600 dark:text-emerald-400' },
              { label: 'Mismatch', value: result.mismatch_count, cls: 'text-amber-600 dark:text-amber-400' },
              { label: `Hanya di ${nameA}`, value: result.missing_in_b_count, cls: 'text-red-600 dark:text-red-400' },
              { label: `Hanya di ${nameB}`, value: result.missing_in_a_count, cls: 'text-blue-600 dark:text-blue-400' },
            ].map((s) => (
              <div key={s.label} className="p-4 rounded-lg shadow bg-white dark:bg-gray-800">
                <div className="text-[11px] uppercase tracking-wide text-gray-500 dark:text-gray-400 truncate" title={s.label}>{s.label}</div>
                <div className={`text-2xl font-bold font-mono mt-1 ${s.cls}`}>{s.value}</div>
              </div>
            ))}
          </div>

          {/* Parse warning */}
          {hasWarnings && (
            <div className="p-4 rounded-lg border border-amber-300 dark:border-amber-700 bg-amber-50 dark:bg-amber-900/20">
              <div className="text-sm font-semibold text-amber-700 dark:text-amber-300">⚠ Perhatian</div>
              {result!.format_warning && <p className="text-xs text-amber-700 dark:text-amber-300 mt-1">{result!.format_warning}</p>}
              {result!.unparsed_a.length > 0 && (
                <details className="mt-2"><summary className="text-xs text-amber-700 dark:text-amber-300 cursor-pointer">
                  {result!.unparsed_a.length} baris di {nameA} tak terbaca (tak ikut dibandingkan)</summary>
                  <pre className="text-[11px] mt-1 max-h-40 overflow-auto text-gray-600 dark:text-gray-300 whitespace-pre-wrap">{result!.unparsed_a.slice(0, 50).join('\n')}</pre>
                </details>
              )}
              {result!.unparsed_b.length > 0 && (
                <details className="mt-2"><summary className="text-xs text-amber-700 dark:text-amber-300 cursor-pointer">
                  {result!.unparsed_b.length} baris di {nameB} tak terbaca (tak ikut dibandingkan)</summary>
                  <pre className="text-[11px] mt-1 max-h-40 overflow-auto text-gray-600 dark:text-gray-300 whitespace-pre-wrap">{result!.unparsed_b.slice(0, 50).join('\n')}</pre>
                </details>
              )}
            </div>
          )}

          {/* Per-field side-by-side tables, or presence table if no field selected */}
          {result.results.length === 0 ? (
            <div className="p-4 rounded-lg shadow bg-white dark:bg-gray-800 text-sm text-gray-500 dark:text-gray-400">
              Tidak ada baris untuk dibandingkan.
            </div>
          ) : activeFields.length === 0 ? (
            <ResultTable title="Kehadiran File" identityLabel={identityLabel} nameA={nameA} nameB={nameB}
              rows={result.results} field={null} />
          ) : (
            activeFields.map((f) => (
              <ResultTable key={f.key as string} title={f.label} identityLabel={identityLabel}
                nameA={nameA} nameB={nameB} rows={result.results} field={f.key} />
            ))
          )}
        </div>
      )}
    </div>
  );
}

function ResultTable({ title, identityLabel, nameA, nameB, rows, field }: {
  title: string; identityLabel: string; nameA: string; nameB: string;
  rows: CheckResult[]; field: keyof FileMetadata | null;
}) {
  return (
    <div className="p-0 rounded-lg shadow bg-white dark:bg-gray-800 overflow-hidden">
      <div className="px-4 py-2 bg-gray-100 dark:bg-gray-700/50 text-sm font-semibold text-gray-800 dark:text-gray-100">{title}</div>
      <div className="overflow-auto max-h-[28rem]">
        <table className="w-full text-xs font-mono">
          <thead className="sticky top-0 z-10 bg-gray-50 dark:bg-gray-800">
            <tr className="text-left text-gray-500 dark:text-gray-400 border-b border-gray-200 dark:border-gray-700">
              <th className="px-3 py-2 w-10">No</th>
              <th className="px-3 py-2">{identityLabel}</th>
              <th className="px-3 py-2 text-emerald-600 dark:text-emerald-400">{nameA}</th>
              <th className="px-3 py-2 text-blue-600 dark:text-blue-400">{nameB}</th>
              <th className="px-3 py-2">Keterangan</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => {
              let va = '—', vb = '—', differ = false;
              // Keterangan is PER-FIELD: a Size table says "Sama" when sizes match,
              // even if the file mismatched on another field. (Presence table keeps
              // the whole-file status.)
              let ket = STATUS_META[r.status] || { label: r.status, cls: '' };
              if (field === null) {
                va = r.source_a_data ? 'ada' : '—';
                vb = r.source_b_data ? 'ada' : '—';
              } else {
                va = cellValue(r.source_a_data, field);
                vb = cellValue(r.source_b_data, field);
                if (r.status === 'MISSING_IN_A' || r.status === 'MISSING_IN_B') {
                  // file absent on one side — keep the missing label
                } else {
                  differ = r.diff_detail.some((d) => d.field === field);
                  ket = differ
                    ? { label: 'Mismatch', cls: 'text-amber-600 dark:text-amber-400' }
                    : { label: 'Match', cls: 'text-emerald-600 dark:text-emerald-400' };
                }
              }
              const valCls = differ ? 'text-red-600 dark:text-red-400 font-bold' : 'text-gray-800 dark:text-gray-200';
              // Highlight non-matching rows so they stand out at a glance:
              // amber = mismatch, blue/red = present on only one side, plain = match.
              const rowState = field === null
                ? r.status
                : (r.status === 'MISSING_IN_A' || r.status === 'MISSING_IN_B')
                  ? r.status
                  : (differ ? 'MISMATCH' : 'MATCH');
              const rowCls = rowState === 'MISMATCH'
                ? 'bg-amber-50 dark:bg-amber-900/20'
                : rowState === 'MISSING_IN_A'
                  ? 'bg-blue-50 dark:bg-blue-900/20'
                  : rowState === 'MISSING_IN_B'
                    ? 'bg-red-50 dark:bg-red-900/20'
                    : '';
              return (
                <tr key={`${r.filename}-${i}`} className={`border-b border-gray-100 dark:border-gray-700/50 ${rowCls}`}>
                  <td className="px-3 py-1.5 text-gray-400">{i + 1}</td>
                  <td className="px-3 py-1.5 text-gray-800 dark:text-gray-200 break-all">{r.filename}</td>
                  <td className={`px-3 py-1.5 break-all ${valCls}`}>{va}</td>
                  <td className={`px-3 py-1.5 break-all ${valCls}`}>{vb}</td>
                  <td className={`px-3 py-1.5 whitespace-nowrap ${ket.cls}`}>{ket.label}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
