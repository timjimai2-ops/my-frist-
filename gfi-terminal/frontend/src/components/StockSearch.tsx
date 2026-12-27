"use client";
import { useEffect, useId, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Search, LoaderCircle } from "lucide-react";
import { read, type Catalog } from "@/lib/api";

export const exchanges = { SH: "沪市", SZ: "深市", BJ: "北交所" };

export default function StockSearch({ global = false }: { global?: boolean }) {
  const router = useRouter();
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const submitPending = useRef(false);
  const generation = useRef(0);
  const [attempt, retry] = useState(0);
  const [query, setQuery] = useState("");
  const [composing, compose] = useState(false);
  const [open, setOpen] = useState(false);
  const [active, select] = useState(-1);
  const [result, setResult] = useState<{ data?: Catalog; error?: string }>({});
  const keyword = query.trim();
  const visible = open && !!keyword && !composing;
  const items = result.data?.items ?? [];

  function close() {
    submitPending.current = false;
    generation.current++;
    setOpen(false);
    select(-1);
  }

  function choose(code: string) {
    close();
    setQuery("");
    input.current?.blur();
    router.push("/stocks?code=" + encodeURIComponent(code));
  }

  function edit(value: string) {
    submitPending.current = false;
    generation.current++;
    setQuery(value);
    select(-1);
    setOpen(true);
    setResult({});
  }

  useEffect(() => {
    if (!global) return;
    function shortcut(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        input.current?.focus();
      }
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, [global]);

  const path = "stocks/search?keyword=" + encodeURIComponent(keyword) + "&page_size=8";
  useEffect(() => {
    if (!visible) return;
    const request = ++generation.current;
    let disposed = false;
    const timer = setTimeout(() => {
      read<Catalog>(path).then(
        (data) => {
          if (disposed || request !== generation.current) return;
          setResult({ data });
          if (submitPending.current) {
            submitPending.current = false;
            if (data.items.length === 1) {
              setOpen(false);
              setQuery("");
              input.current?.blur();
              router.push("/stocks?code=" + encodeURIComponent(data.items[0].thscode));
            } else if (data.items.length) select(0);
          }
        },
        (e) => {
          if (!disposed && request === generation.current) setResult({ error: e.message });
        },
      );
    }, 250);
    return () => {
      clearTimeout(timer);
      disposed = true;
    };
  }, [visible, path, query, router, attempt]);

  useEffect(() => {
    if (active >= 0)
      document.getElementById(id + "-" + active)?.scrollIntoView({ block: "nearest" });
  }, [id, active]);

  return (
    <form
      className={global ? "search stockSearch" : "stockSearch"}
      onSubmit={(e) => {
        e.preventDefault();
        if (composing || !keyword) return;
        if (items[active]) return choose(items[active].thscode);
        if (/^[0-9]{6}[.](SH|SZ|BJ)$/i.test(keyword)) return choose(keyword.toUpperCase());
        if (!open) {
          input.current?.focus();
          setOpen(true);
          submitPending.current = true;
          return;
        }
        if (result.data) {
          if (items.length === 1) choose(items[0].thscode);
          else if (items.length) select(0);
          return;
        }
        submitPending.current = true;
        if (result.error) {
          setResult({});
          retry((v) => v + 1);
        }
      }}
    >
      {global && <Search size={16} />}
      <input
        ref={input}
        role="combobox"
        autoComplete="off"
        aria-autocomplete="list"
        aria-label={global ? "全局股票搜索" : "个股搜索"}
        placeholder="搜索股票名称或代码"
        maxLength={64}
        aria-expanded={visible}
        aria-controls={visible ? id : undefined}
        aria-activedescendant={active >= 0 ? id + "-" + active : undefined}
        value={query}
        onFocus={() => setOpen(true)}
        onBlur={close}
        onChange={(e) => edit(e.target.value)}
        onCompositionStart={() => compose(true)}
        onCompositionEnd={(e) => {
          compose(false);
          edit(e.currentTarget.value);
        }}
        onKeyDown={(e) => {
          if (e.nativeEvent.isComposing || composing) return;
          if (e.key === "Escape") {
            e.preventDefault();
            close();
          }
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            setOpen(true);
            if (items.length)
              select(
                e.key === "ArrowDown"
                  ? (active + 1) % items.length
                  : active <= 0
                    ? items.length - 1
                    : active - 1,
              );
          }
        }}
      />
      {global ? (
        <kbd>Ctrl K</kbd>
      ) : (
        <button type="submit" className="btn" onMouseDown={(e) => e.preventDefault()}>
          <Search size={15} />
          查询
        </button>
      )}
      {visible && (
        <div className="suggestions" id={id} role="listbox" aria-label="股票候选">
          {items.map((r, i) => (
            <button
              type="button"
              tabIndex={-1}
              role="option"
              key={r.thscode}
              id={id + "-" + i}
              aria-selected={active === i}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => choose(r.thscode)}
            >
              <b>{r.name}</b>
              <code>{r.thscode}</code>
              <small>{exchanges[r.exchange]}</small>
            </button>
          ))}
          {!items.length && (
            <div role="status">
              {result.error ||
                (result.data ? (
                  "未找到匹配的股票"
                ) : (
                  <>
                    <LoaderCircle size={15} className="animate-spin" />
                    正在搜索…
                  </>
                ))}
            </div>
          )}
        </div>
      )}
    </form>
  );
}
