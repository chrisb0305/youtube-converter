import { formatBytes } from "../lib";
import type { FormatRow } from "../types";

export function FormatsTable({ formats }: { formats: FormatRow[] }) {
  return (
    <details className="group rounded-xl border border-slate-200 dark:border-slate-800">
      <summary className="cursor-pointer px-4 py-3 text-sm font-medium select-none">
        Inspect all available streams ({formats.length})
      </summary>
      <div className="max-h-80 overflow-auto border-t border-slate-200 dark:border-slate-800">
        <table className="w-full text-left text-xs">
          <thead className="sticky top-0 bg-slate-100 text-slate-600 dark:bg-slate-900 dark:text-slate-400">
            <tr>
              {["ID", "Type", "Quality", "Resolution", "FPS", "Video", "Audio", "Bitrate", "Size", "Ext"].map((h) => (
                <th key={h} className="px-3 py-2 font-medium whitespace-nowrap">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
            {formats.map((f) => (
              <tr key={f.format_id + f.kind}>
                <td className="px-3 py-1.5 font-mono">{f.format_id}</td>
                <td className="px-3 py-1.5 whitespace-nowrap">{f.kind}</td>
                <td className="px-3 py-1.5 whitespace-nowrap">
                  {f.quality ?? "—"}
                  {f.hdr ? " HDR" : ""}
                </td>
                <td className="px-3 py-1.5">{f.resolution ?? "—"}</td>
                <td className="px-3 py-1.5">{f.fps ?? "—"}</td>
                <td className="px-3 py-1.5">{f.vcodec ?? "—"}</td>
                <td className="px-3 py-1.5">{f.acodec ?? "—"}</td>
                <td className="px-3 py-1.5 whitespace-nowrap">
                  {f.abr ? `${f.abr} kbps` : f.tbr ? `${f.tbr} kbps` : "—"}
                </td>
                <td className="px-3 py-1.5 whitespace-nowrap">{formatBytes(f.filesize)}</td>
                <td className="px-3 py-1.5">{f.ext ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}
