"use client";

import Link from "next/link";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { ArrowLeft, ArrowUpRight, BookOpen, ChevronRight, CircleAlert, FileText } from "lucide-react";
import { useAuth } from "@/components/AuthProvider";

type MarkdownBlock =
  | { type: "heading"; level: number; id: string; text: string }
  | { type: "paragraph"; lines: string[] }
  | { type: "list"; ordered: boolean; items: string[] }
  | { type: "table"; rows: string[][] }
  | { type: "quote"; text: string }
  | { type: "rule" };

type TocItem = { id: string; text: string; level: number };

function slugify(value: string): string {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
}

function isBlockStart(lines: string[], index: number): boolean {
  const line = lines[index] ?? "";
  return (
    /^#{1,6}\s+/.test(line) ||
    /^\s*---\s*$/.test(line) ||
    /^>\s?/.test(line) ||
    /^\s*[-*+]\s+/.test(line) ||
    /^\s*\d+[.)]\s+/.test(line) ||
    (line.trim().startsWith("|") && /^\s*\|?[-:\s|]+\|?\s*$/.test(lines[index + 1] ?? ""))
  );
}

function parseTableRow(line: string): string[] {
  return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());
}

function parseMarkdown(source: string): MarkdownBlock[] {
  const lines = source.replace(/\r\n/g, "\n").split("\n");
  const blocks: MarkdownBlock[] = [];
  let index = 0;

  while (index < lines.length) {
    const line = lines[index];
    if (!line.trim()) {
      index += 1;
      continue;
    }

    const heading = line.match(/^(#{1,6})\s+(.+)$/);
    if (heading) {
      const text = heading[2].trim();
      blocks.push({ type: "heading", level: heading[1].length, id: slugify(text), text });
      index += 1;
      continue;
    }

    if (/^\s*---\s*$/.test(line)) {
      blocks.push({ type: "rule" });
      index += 1;
      continue;
    }

    if (/^>\s?/.test(line)) {
      const quoteLines: string[] = [];
      while (index < lines.length && /^>\s?/.test(lines[index])) {
        quoteLines.push(lines[index].replace(/^>\s?/, "").trim());
        index += 1;
      }
      blocks.push({ type: "quote", text: quoteLines.join(" ") });
      continue;
    }

    if (
      line.trim().startsWith("|") &&
      /^\s*\|?[-:\s|]+\|?\s*$/.test(lines[index + 1] ?? "")
    ) {
      const rows: string[][] = [parseTableRow(line)];
      index += 2;
      while (index < lines.length && lines[index].trim().startsWith("|")) {
        rows.push(parseTableRow(lines[index]));
        index += 1;
      }
      blocks.push({ type: "table", rows });
      continue;
    }

    const listMatch = line.match(/^\s*(?:([-*+])|(\d+)[.)])\s+(.+)$/);
    if (listMatch) {
      const ordered = Boolean(listMatch[2]);
      const items: string[] = [];
      while (index < lines.length) {
        const itemMatch = lines[index].match(/^\s*(?:([-*+])|(\d+)[.)])\s+(.+)$/);
        if (!itemMatch || Boolean(itemMatch[2]) !== ordered) break;
        items.push(itemMatch[3].trim());
        index += 1;
      }
      blocks.push({ type: "list", ordered, items });
      continue;
    }

    const paragraphLines: string[] = [];
    while (index < lines.length && lines[index].trim() && !isBlockStart(lines, index)) {
      paragraphLines.push(lines[index]);
      index += 1;
    }
    if (paragraphLines.length === 0) {
      paragraphLines.push(lines[index]);
      index += 1;
    }
    blocks.push({ type: "paragraph", lines: paragraphLines });
  }

  return blocks;
}

function renderInline(value: string, keyPrefix: string) {
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)/g;
  const output: ReactNode[] = [];
  let cursor = 0;
  let match: RegExpExecArray | null;
  let tokenIndex = 0;

  while ((match = pattern.exec(value)) !== null) {
    if (match.index > cursor) {
      output.push(value.slice(cursor, match.index));
    }
    const token = match[0];
    if (token.startsWith("**")) {
      output.push(<strong key={`${keyPrefix}-b-${tokenIndex}`} className="font-semibold text-slate-900">{token.slice(2, -2)}</strong>);
    } else if (token.startsWith("`")) {
      output.push(<code key={`${keyPrefix}-c-${tokenIndex}`} className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[0.92em] text-slate-800">{token.slice(1, -1)}</code>);
    } else {
      output.push(<em key={`${keyPrefix}-i-${tokenIndex}`} className="italic text-slate-800">{token.slice(1, -1)}</em>);
    }
    cursor = match.index + token.length;
    tokenIndex += 1;
  }

  if (cursor < value.length) output.push(value.slice(cursor));
  return output;
}

function InlineText({ value, keyPrefix }: { value: string; keyPrefix: string }) {
  return <>{renderInline(value, keyPrefix)}</>;
}

function MarkdownContent({ source }: { source: string }) {
  const blocks = useMemo(() => parseMarkdown(source), [source]);

  return (
    <div className="min-w-0">
      {blocks.map((block, index) => {
        if (block.type === "heading") {
          const id = block.id || `section-${index}`;
          if (block.level === 1) {
            return <h1 key={id} id={id} className="mb-5 text-3xl font-semibold leading-tight tracking-tight text-slate-950 sm:text-4xl"><InlineText value={block.text} keyPrefix={id} /></h1>;
          }
          if (block.level === 2) {
            return <h2 key={id} id={id} className="mb-4 mt-12 scroll-mt-8 border-b border-slate-200 pb-3 text-xl font-semibold tracking-tight text-slate-950 sm:text-2xl"><InlineText value={block.text} keyPrefix={id} /></h2>;
          }
          if (block.level === 3) {
            return <h3 key={id} id={id} className="mb-3 mt-8 scroll-mt-8 text-base font-semibold tracking-tight text-slate-900 sm:text-lg"><InlineText value={block.text} keyPrefix={id} /></h3>;
          }
          return <h4 key={id} id={id} className="mb-2 mt-6 scroll-mt-8 text-sm font-semibold text-slate-900"><InlineText value={block.text} keyPrefix={id} /></h4>;
        }

        if (block.type === "paragraph") {
          return (
            <p key={index} className="mb-5 text-[13px] leading-7 text-slate-700 sm:text-sm">
              {block.lines.map((line, lineIndex) => (
                <span key={lineIndex}>
                  {lineIndex > 0 && (block.lines[lineIndex - 1].endsWith("  ") ? <br /> : " ")}
                  <InlineText value={line.replace(/\s+$/, "")} keyPrefix={`p-${index}-${lineIndex}`} />
                </span>
              ))}
            </p>
          );
        }

        if (block.type === "list") {
          const List = block.ordered ? "ol" : "ul";
          return (
            <List
              key={index}
              className={`mb-6 ml-5 space-y-2 text-[13px] leading-7 text-slate-700 sm:text-sm ${block.ordered ? "list-decimal" : "list-disc"}`}
            >
              {block.items.map((item, itemIndex) => (
                <li key={itemIndex} className="pl-1"><InlineText value={item} keyPrefix={`l-${index}-${itemIndex}`} /></li>
              ))}
            </List>
          );
        }

        if (block.type === "table") {
          const [header, ...rows] = block.rows;
          return (
            <div key={index} className="mb-7 w-full overflow-x-auto rounded-lg border border-slate-200 bg-white">
              <table className="w-full min-w-[640px] border-collapse text-left text-xs leading-5">
                <thead className="bg-slate-100 text-[10px] font-bold uppercase tracking-[0.08em] text-slate-600">
                  <tr>{header.map((cell, cellIndex) => <th key={cellIndex} className="border-b border-slate-200 px-3 py-3 align-top"><InlineText value={cell} keyPrefix={`th-${index}-${cellIndex}`} /></th>)}</tr>
                </thead>
                <tbody>
                  {rows.map((row, rowIndex) => (
                    <tr key={rowIndex} className="odd:bg-white even:bg-slate-50/70">
                      {header.map((_, cellIndex) => (
                        <td key={cellIndex} className="border-b border-slate-100 px-3 py-3 align-top text-slate-700">
                          <InlineText value={row[cellIndex] ?? ""} keyPrefix={`td-${index}-${rowIndex}-${cellIndex}`} />
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }

        if (block.type === "quote") {
          return <blockquote key={index} className="mb-7 rounded-r-lg border-l-4 border-slate-300 bg-slate-50 px-4 py-3 text-[13px] leading-7 text-slate-700 sm:text-sm"><InlineText value={block.text} keyPrefix={`q-${index}`} /></blockquote>;
        }

        return <hr key={index} className="my-8 border-slate-200" />;
      })}
    </div>
  );
}

export default function Domain01GuidebookReader() {
  const { isAuthenticated, workspaces } = useAuth();
  const [documentText, setDocumentText] = useState("");
  const [loadError, setLoadError] = useState(false);
  const workspaceId = workspaces[0]?.workspace_id;

  useEffect(() => {
    let active = true;
    fetch("/guidebooks/v2/domain-01-evidence-acquisition.md", { cache: "force-cache" })
      .then((response) => {
        if (!response.ok) throw new Error("Guidebook content request failed.");
        return response.text();
      })
      .then((text) => {
        if (active) setDocumentText(text);
      })
      .catch(() => {
        if (active) setLoadError(true);
      });
    return () => { active = false; };
  }, []);

  const toc = useMemo<TocItem[]>(() => {
    if (!documentText) return [];
    return parseMarkdown(documentText)
      .filter((block): block is Extract<MarkdownBlock, { type: "heading" }> =>
        block.type === "heading" && (block.level === 2 || block.level === 3),
      )
      .map((block) => ({ id: block.id, text: block.text.replace(/\*\*/g, ""), level: block.level }));
  }, [documentText]);

  return (
    <div className="min-h-screen bg-[#f5f7fa] text-slate-950">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex w-full max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-4 sm:px-6 lg:px-8">
          <Link href="/guidebooks" className="inline-flex items-center gap-2 text-xs font-semibold text-slate-600 transition hover:text-slate-950">
            <ArrowLeft className="h-4 w-4" /> Guidebook Centre
          </Link>
          <div className="flex items-center gap-2">
            {isAuthenticated && workspaceId ? (
              <Link href={`/workspace/${workspaceId}/evidence-acquisition`} className="inline-flex min-h-9 items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-[10px] font-semibold text-slate-700 transition hover:border-slate-300 hover:bg-slate-50">
                Open operational domain <ArrowUpRight className="h-3.5 w-3.5" />
              </Link>
            ) : (
              <Link href="/login?redirect=%2Fguidebooks%2Fdomains%2Fevidence-acquisition" className="inline-flex min-h-9 items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-[10px] font-semibold text-slate-700 transition hover:border-slate-300 hover:bg-slate-50">
                Sign in for workspace access <ArrowUpRight className="h-3.5 w-3.5" />
              </Link>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1440px] px-4 pb-20 pt-6 sm:px-6 lg:px-8">
        <div className="mb-5 flex flex-wrap items-center gap-2 text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">
          <span>Guidebooks V2</span><ChevronRight className="h-3 w-3" /><span>Domain 01</span><ChevronRight className="h-3 w-3" /><span className="text-slate-700">Evidence Acquisition</span>
        </div>

        <section className="mb-6 rounded-xl border border-amber-200 bg-amber-50/70 p-4 sm:p-5">
          <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.14em] text-amber-900">
            <FileText className="h-4 w-4" /> Public review preview · Draft
          </div>
          <p className="mt-2 max-w-5xl text-xs leading-6 text-amber-950 sm:text-sm">
            This is the Domain 01 customer-facing candidate for product-owner review. It is available here for word-by-word review, but it has not yet been approved as the authoritative customer guidebook. Internal audit findings and reviewer appendices are kept out of this reader.
          </p>
        </section>

        {loadError ? (
          <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-5 text-sm text-rose-900">
            <div className="flex items-center gap-2 font-semibold"><CircleAlert className="h-4 w-4" /> Guidebook content could not be loaded.</div>
            <p className="mt-2 text-xs leading-5">The public content asset is unavailable. Return to the Guidebook Centre or try the source document link.</p>
            <a href="/guidebooks/v2/domain-01-evidence-acquisition.md" className="mt-3 inline-flex text-xs font-semibold underline underline-offset-2">Open Markdown source</a>
          </div>
        ) : !documentText ? (
          <div role="status" className="rounded-xl border border-slate-200 bg-white p-8 text-sm text-slate-500">
            Loading Domain 01 guidebook…
          </div>
        ) : (
          <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_260px] lg:items-start">
            <article className="min-w-0 rounded-xl border border-slate-200 bg-white px-5 py-6 shadow-[0_1px_2px_rgba(15,23,42,0.04)] sm:px-8 sm:py-9">
              <MarkdownContent source={documentText} />
              <div className="mt-12 border-t border-slate-200 pt-5">
                <Link href="/guidebooks" className="inline-flex items-center gap-2 text-xs font-semibold text-slate-700 hover:text-slate-950">
                  <ArrowLeft className="h-4 w-4" /> Return to Guidebook Centre
                </Link>
              </div>
            </article>

            <aside className="order-first lg:order-last">
              <div className="rounded-xl border border-slate-200 bg-white p-4 lg:sticky lg:top-5">
                <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.13em] text-slate-700">
                  <BookOpen className="h-4 w-4" /> On this page
                </div>
                <nav aria-label="Guidebook contents" className="mt-3 max-h-[70vh] space-y-1 overflow-y-auto pr-1">
                  {toc.map((item) => (
                    <a
                      key={item.id}
                      href={`#${item.id}`}
                      className={`block rounded-md px-2 py-1.5 text-[10px] leading-4 transition hover:bg-slate-100 hover:text-slate-950 ${item.level === 3 ? "pl-5 text-slate-500" : "font-semibold text-slate-700"}`}
                    >
                      {item.text}
                    </a>
                  ))}
                </nav>
              </div>
            </aside>
          </div>
        )}
      </main>
    </div>
  );
}
