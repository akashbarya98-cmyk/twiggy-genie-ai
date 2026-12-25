import React, { useState } from "react";
import { ChevronDown, ChevronRight, CheckCircle2, Loader2, Wrench } from "lucide-react";
import type { Telemetry, ToolTrace } from "../types";

interface Props {
  traces?: ToolTrace[];
  telemetry?: Telemetry;
}

export const ToolTraceList: React.FC<Props> = ({ traces, telemetry }) => {
  const [openIdx, setOpenIdx] = useState<number | null>(null);

  if ((!traces || traces.length === 0) && !telemetry) return null;

  return (
    <div className="mb-2.5 space-y-1.5">
      {traces && traces.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {traces.map((trace, idx) => {
            const isOpen = openIdx === idx;
            const isDone = trace.status !== "running";
            return (
              <div key={`${trace.name}-${idx}`} className="w-full sm:w-auto">
                <button
                  type="button"
                  onClick={() => setOpenIdx(isOpen ? null : idx)}
                  className="inline-flex items-center gap-1.5 rounded-full border border-orange-200 bg-orange-50/80 px-2.5 py-1 text-xs font-medium text-orange-800 transition hover:bg-orange-100"
                >
                  {isDone ? (
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                  ) : (
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-[#FC8019]" />
                  )}
                  <Wrench className="h-3 w-3 text-[#FC8019]" />
                  <span className="font-mono">{trace.name}</span>
                  {trace.duration_ms !== undefined && (
                    <span className="text-[11px] text-orange-600">{trace.duration_ms}ms</span>
                  )}
                  {isOpen ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
                </button>
                {isOpen && (
                  <div className="mt-1.5 rounded-lg border border-slate-200 bg-slate-900 p-2.5 text-[11px] text-slate-100 shadow-sm">
                    <div className="mb-1 font-semibold text-orange-300">Args:</div>
                    <pre className="overflow-x-auto whitespace-pre-wrap break-words font-mono text-slate-200">
                      {JSON.stringify(trace.args, null, 2)}
                    </pre>
                    {trace.result !== undefined && (
                      <>
                        <div className="mb-1 mt-2 font-semibold text-emerald-300">Result:</div>
                        <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words font-mono text-slate-200">
                          {JSON.stringify(trace.result, null, 2)}
                        </pre>
                      </>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {telemetry && (
        <div className="inline-flex items-center gap-2 rounded-md bg-slate-100 px-2 py-0.5 text-[11px] text-slate-500">
          <span>
            {telemetry.provider}/{telemetry.model}
          </span>
          <span>•</span>
          <span>{telemetry.latency_ms}ms</span>
          <span>•</span>
          <span>{telemetry.prompt_tokens + telemetry.completion_tokens} tok</span>
        </div>
      )}
    </div>
  );
};
