import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { modules } from "@/lib/modules";

export default async function Page({ params }: { params: Promise<{ module: string }> }) {
  const slug = (await params).module;
  if (slug === "market") redirect("/");
  const m = modules.find((i) => i.slug === slug);
  if (!m) notFound();
  return (
    <>
      <div className="title">
        <h1>{m.name}</h1>
      </div>
      <section className="panel pending">
        <m.icon size={42} />
        <h2>{m.en}</h2>
        <span className="badge">{m.status}</span>
        <p>{m.note}</p>
        <Link className="btn" href={["technical", "watchlist"].includes(slug) ? "/stocks" : "/"}>
          {["technical", "watchlist"].includes(slug) ? "查询个股行情" : "返回市场总览"}
        </Link>
      </section>
    </>
  );
}
