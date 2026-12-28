"use client";
import { useState } from "react";
import { CalendarDays } from "lucide-react";

const ranges = [
  ["1m", "1个月"],
  ["3m", "3个月"],
  ["6m", "6个月"],
  ["1y", "1年"],
  ["3y", "3年"],
  ["5y", "5年"],
  ["10y", "10年"],
  ["all", "全部"],
];

export function RangePicker({ query, change }: { query: string; change: (q: string) => void }) {
  const [custom, setCustom] = useState(false);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  return (
    <div className="ranges">
      {ranges.map(([id, label]) => (
        <button
          key={id}
          aria-pressed={!custom && query === "span=" + id}
          onClick={() => {
            setCustom(false);
            change("span=" + id);
          }}
        >
          {label}
        </button>
      ))}
      <button aria-pressed={custom} onClick={() => setCustom(true)}>
        <CalendarDays size={14} />
        自定义
      </button>
      {custom && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            change("start_date=" + from + "&end_date=" + to);
          }}
        >
          <input
            aria-label="起始日期"
            type="date"
            value={from}
            required
            max={to}
            onChange={(e) => setFrom(e.target.value)}
          />
          至
          <input
            aria-label="截止日期"
            type="date"
            value={to}
            required
            min={from}
            onChange={(e) => setTo(e.target.value)}
          />
          <button type="submit">应用</button>
        </form>
      )}
    </div>
  );
}
