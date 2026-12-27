"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  CircleHelp,
  PanelLeft,
  Menu,
  Search,
  Database,
  ChevronRight,
  X,
  ChartSpline,
} from "lucide-react";
import { modules } from "@/lib/modules";
import { clock, colors } from "@/lib/format";

export default function Shell({ children }: { children: React.ReactNode }) {
  const [mini, setMini] = useState(false);
  const [open, setOpen] = useState(false);
  const [time, setTime] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const path = usePathname();
  const router = useRouter();
  useEffect(() => {
    const timer = setInterval(() => setTime(clock(Date.now(), false)), 1000);
    function key(e: KeyboardEvent) {
      if (e.key.toLowerCase() === "k" && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        input.current?.focus();
      }
      if (e.key === "Escape") setOpen(false);
    }
    window.addEventListener("keydown", key);
    return () => {
      clearInterval(timer);
      window.removeEventListener("keydown", key);
    };
  }, []);
  const nav = modules.map((m) => (
    <Link
      key={m.slug}
      href={"/" + m.slug}
      title={m.name + (m.status ? " · " + m.status : "")}
      className={path === "/" + m.slug ? "active" : ""}
      onClick={() => setOpen(false)}
    >
      <m.icon size={18} />
      <span>{m.name}</span>
      {m.status && <i aria-label={m.status} />}
    </Link>
  ));
  return (
    <div
      style={{ "--up": colors.up, "--down": colors.down } as React.CSSProperties}
      className={"shell" + (mini ? " mini" : "") + (open ? " opened" : "")}
    >
      {open && <button className="shade" aria-label="关闭导航" onClick={() => setOpen(false)} />}
      <aside>
        <Link href="/" className="brand" onClick={() => setOpen(false)}>
          <svg width="34" height="34" viewBox="0 0 36 36" fill="currentColor" aria-hidden="true">
            <path d="M3 25V14L10 10V29L3 33Z" opacity=".62" />
            <path d="M14 27V8L21 4V23Z" />
            <path d="M25 21V4L32 0V17Z" opacity=".82" />
            <path d="M14 31L32 21V27L14 36Z" />
          </svg>
          <strong>GFI</strong>
        </Link>
        <nav>
          <small>市场研究</small>
          {nav.slice(0, 6)}
          <small>投研工具</small>
          {nav.slice(6)}
          <small>快捷访问</small>
          <Link
            href="/stocks"
            title="个股行情"
            className={path === "/stocks" ? "active" : ""}
            onClick={() => setOpen(false)}
          >
            <ChartSpline size={18} />
            <span>个股行情</span>
            <ChevronRight className="ml-auto" size={15} />
          </Link>
        </nav>
        <div className="sidefoot">
          <Database size={17} />
          <div>
            DuckDB 本地仓库<small>历史行情 · 只读</small>
          </div>
        </div>
      </aside>
      <div className="workspace">
        <header>
          <button
            className="iconbtn toggle"
            aria-label="收缩或展开侧栏"
            onClick={() => setMini(!mini)}
          >
            <PanelLeft size={18} />
          </button>
          <button className="iconbtn mobile" aria-label="打开导航" onClick={() => setOpen(true)}>
            <Menu size={21} />
          </button>
          <span className="product">China A-Share Intelligence</span>
          <form
            className="search"
            onSubmit={(e) => {
              e.preventDefault();
              const field = input.current!;
              const code = field.value.trim().toUpperCase();
              if (!/^\d{6}\.(SH|SZ|BJ)$/.test(code)) {
                field.setCustomValidity("请输入完整代码，例如 600519.SH");
                field.reportValidity();
                return;
              }
              router.push("/stocks?code=" + code);
              field.value = "";
              field.blur();
            }}
          >
            <Search size={16} />
            <input
              ref={input}
              aria-label="搜索股票代码"
              onChange={(e) => e.target.setCustomValidity("")}
              placeholder="搜索代码，如 600519.SH"
            />
            <kbd>Ctrl K</kbd>
          </form>
          <div className="headtime">
            北京时间 <b>{time || "--:--:--"}</b>
          </div>
          <button
            className="iconbtn"
            aria-label="数据说明"
            onClick={() => dialog.current?.showModal()}
          >
            <CircleHelp size={19} />
          </button>
        </header>
        <main>{children}</main>
      </div>
      <dialog ref={dialog}>
        <div className="flex justify-between">
          <h2>数据说明</h2>
          <button aria-label="关闭" onClick={() => dialog.current?.close()}>
            <X size={18} />
          </button>
        </div>
        <p>
          指数来自同花顺快照，时间为来源就绪时间。历史行情来自本地
          DuckDB，按北京时间的交易日期展示。
        </p>
        <p>
          partial 表示覆盖不完整或证券状态尚未核验。样本统计不代表完整 A
          股市场。未复权价格可能受分红、送股和配股影响。
        </p>
        <p>导航中的空心圆表示模块尚未开放。使用 Ctrl K 可按股票代码查询历史日 K。</p>
      </dialog>
    </div>
  );
}
