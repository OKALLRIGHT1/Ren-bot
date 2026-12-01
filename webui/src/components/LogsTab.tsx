import React, { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { api } from "../api";

export const LogsTab: React.FC = () => {
  const [files, setFiles] = useState<string[]>([]);
  const [selected, setSelected] = useState("");
  const [content, setContent] = useState("");
  const [loading, setLoading] = useState(false);

  const loadTail = async (fname: string) => {
    if (!fname) return;
    setLoading(true);
    try {
      const res = await api.tailLog(fname, 160);
      const txt = res.content || (res.lines ? res.lines.join("\n") : "");
      setContent(txt || "(日志为空)");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    api
      .listLogs()
      .then((res) => {
        const list = (res.files || []).map((f) => f.name).filter(Boolean);
        setFiles(list);
        if (list.length > 0) {
          setSelected(list[0]);
          loadTail(list[0]);
        }
      })
      .catch(() => {});
  }, []);

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-3">
        <select
          value={selected}
          onChange={(e) => {
            setSelected(e.target.value);
            loadTail(e.target.value);
          }}
          className="themed-input rounded-xl px-3 py-2 text-xs"
        >
          {files.map((f) => (
            <option key={f} value={f}>
              {f}
            </option>
          ))}
        </select>
        <button
          onClick={() => loadTail(selected)}
          className="flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs soft-panel text-sub hover:text-main"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          刷新日志
        </button>
      </div>
      <pre className="glass-card rounded-2xl p-4 text-[11px] leading-relaxed font-mono text-sub overflow-auto max-h-[65vh] whitespace-pre-wrap">
        {content || "正在加载日志..."}
      </pre>
    </div>
  );
};
