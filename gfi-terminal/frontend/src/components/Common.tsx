import dynamic from "next/dynamic";
import { AlertTriangle, LoaderCircle, RefreshCw } from "lucide-react";
export const Chart = dynamic(() => import("./Chart"), { ssr: false, loading: () => <Wait /> });
export function Wait({ error }: { error?: string }) {
  return (
    <div className="wait" role="status">
      {error ? <AlertTriangle size={17} /> : <LoaderCircle className="animate-spin" size={17} />}
      {error || "正在读取数据…"}
    </div>
  );
}
export function Quality({ status }: { status?: string }) {
  if (!status) return null;
  return (
    <span className={status === "complete" ? "badge complete" : "badge"}>
      <span />{" "}
      {status === "partial" ? "部分覆盖" : status === "complete" ? "覆盖完整" : "数据不可用"} ·{" "}
      {status}
    </span>
  );
}
export function Refresh({ onClick }: { onClick: () => void }) {
  return (
    <button className="btn refresh" onClick={onClick} title="重新获取数据">
      <RefreshCw size={15} />
      刷新
    </button>
  );
}
export function Dot({ color }: { color: string }) {
  return <i style={{ backgroundColor: color }} className="dot" />;
}
