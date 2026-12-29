import { useEffect, useState } from "react";
import { api } from "../api";
import { pageMm } from "../layout/units";
import { BlockView } from "../render/BlockView";
import { pendingCharts } from "../render/Chart";
import { pendingHyphenation } from "../render/hyphenate";
import { pendingFonts, useDocFonts } from "../fonts";
import { Fragment, Page, PageFurniture } from "../render/Page";
import { effectiveTheme, pageDesign, themeVars } from "../render/theme";
import { blockFill } from "../render/layoutBlocks";
import { CLIPS, langCode, pinHeight, useDocLayout } from "../render/useDocLayout";
import { pageNumbers, usesPageToken } from "../layout/numbering";
import type { AppConfig, Doc } from "../types";

declare global {
  interface Window {
    __codraftReady?: boolean;
  }
}

/** /print/:id — the read-only page renderer that export and view_pages capture. */
export function PrintView({ docId }: { docId: string }) {
  const [doc, setDoc] = useState<Doc | null>(null);
  const [cfg, setCfg] = useState<AppConfig | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    window.__codraftReady = false;
    // ?preview=pending: the document with its pending suggestions applied (the agent's view).
    const preview = new URLSearchParams(window.location.search).get("preview") === "pending";
    Promise.all([api.getDoc(docId, preview), api.config()]).then(([d, c]) => {
      // A PDF's /Title is the print page's title: the document's, not the app's (gh #89).
      document.title = d.title || "Untitled";
      // And its /Lang is the page's language (gh #96).
      document.documentElement.lang = langCode(d.settings);
      setDoc(d);
      setCfg(c);
    }).catch((e) => setErr(String(e.message || e)));
  }, [docId]);

  if (err) return <div style={{ padding: 40 }}>Could not load document: {err}</div>;
  if (!doc || !cfg) return null;
  return <PrintPages doc={doc} cfg={cfg} />;
}

function PrintPages({ doc, cfg }: { doc: Doc; cfg: AppConfig }) {
  const theme = effectiveTheme(cfg.themes, doc.settings, cfg.default_theme);
  const fontTick = useDocFonts(theme, cfg.web_fonts !== false);
  const { layout, geo, ctx, measureNode, ready, measured } = useDocLayout(doc.blocks, doc.settings, theme, false, true);
  const firstBody = layout.pages.find((p) => p.kind === "body")?.number;
  const byId = Object.fromEntries(doc.blocks.map((b) => [b.id, b]));
  const numbering = pageNumbers(layout.pages, {
    start: doc.settings.page_number_start ?? 1,
    numberCoverPages: !!doc.settings.number_cover_pages,
    unnumbered: doc.settings.unnumbered_pages || [],
  });
  const pctx = { ...ctx, title: doc.title, pageCount: numbering.last };
  const [w, h] = pageMm(doc.settings);
  const pageless = doc.settings.mode === "pageless";

  useEffect(() => {
    if (!ready) return;
    let alive = true;
    const check = () => {
      if (!alive) return;
      const imgs = Array.from(document.images);
      const imagesDone = imgs.every((i) => i.complete);
      const fontsDone = pendingFonts.count === 0 && (document.fonts?.status ?? "loaded") === "loaded";
      if (pendingCharts.count === 0 && pendingHyphenation.count === 0 && imagesDone && fontsDone) {
        requestAnimationFrame(() => requestAnimationFrame(() => {
          if (!alive) return;
          window.__codraftReady = true;
          if (new URLSearchParams(window.location.search).get("autoprint")) setTimeout(() => window.print(), 150);
        }));
      } else {
        setTimeout(check, 100);
      }
    };
    window.__codraftReady = false;
    const t = setTimeout(check, 50);
    return () => {
      alive = false;
      clearTimeout(t);
    };
  }, [ready, layout, measured, fontTick]);

  const pageCss = pageless
    ? `@page { size: ${geo.pageW / (96 / 25.4)}mm ${(layout.pages[0]?.height || 0) / (96 / 25.4) + 40}mm; margin: 0 }`
    : `@page { size: ${w}mm ${h}mm; margin: 0 }`;

  return (
    <div id="cd-print-root" className="cd-print">
      <style>{pageCss}</style>
      <div className="cd-doc cd-pages" style={themeVars(theme)} lang={langCode(doc.settings)}>
        {layout.pages.map((p) => (
          <Page key={p.number} page={p} geo={geo} kind={p.kind}
            decor={p.kind === "body" ? null : pageDesign(p.kind, doc.settings, theme)}
            furniture={<PageFurniture settings={doc.settings} geo={geo} page={p} firstBody={p.number === firstBody}
              pageNo={numbering.map[p.number] ?? undefined} ctx={pctx} />}
            renderItem={(it) => {
            const b = byId[it.id];
            if (!b) return null;
            const pageNo = numbering.map[p.number] ?? undefined;
            if (pageNo === undefined && b.layout.pin && usesPageToken(b.content)) return null; // unnumbered page
            const fixed = pinHeight(b) || b.layout.height;
            // Cut off: taller than the page, or content taller than the block's fixed height.
            const cut = it.overflow || (!!fixed && CLIPS.has(b.type) && (measured[b.id]?.natural ?? 0) > fixed + 1);
            return (
              <div key={`${it.id}-${it.offset}`} className="cd-item" data-block-id={it.id} data-type={b.type} data-fragment={it.fragment ? "1" : "0"}
                // A masthead repeated on every page is read out, and bookmarked, once (gh #96).
                aria-hidden={it.repeated || undefined}
                data-overflow={cut ? "1" : "0"}
                data-natural={cut && fixed && measured[b.id]?.natural ? Math.ceil(measured[b.id].natural) : undefined}
                data-box={cut && fixed ? Math.round(fixed) : undefined}
                data-raster={blockFill(b, theme) ? "1" : "0"} style={{ position: "absolute", left: it.x, top: it.y, width: it.w, height: it.h }}>
                <Fragment item={it}>
                  <BlockView block={b} width={it.w} ctx={pctx} fixedHeight={fixed} pageNo={pageNo} />
                </Fragment>
              </div>
            );
          }} />
        ))}
      </div>
      {measureNode}
    </div>
  );
}
