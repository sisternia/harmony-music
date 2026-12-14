// テイクの楽譜 (MusicXML) を画面いっぱいに出す。描くのはブラウザ内の Verovio (WebAssembly) なので、
// MuseScore などの楽譜ソフトは要らない。印刷は A4 で描き直して別の窓からブラウザの印刷 (PDF にもできる) を使う
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api, urls, type HandSize } from "../../features/user/studio/api";
import { loadVerovioToolkit as loadToolkit, type Toolkit } from "../../features/user/studio/utils/verovio";
import { useT } from "../../i18n";
import { Icon } from "../ui/StudioIcon";
import { colors } from "@/theme/colors";

const COMMON = { svgViewBox: true, footer: "none", breaks: "auto", font: "Leipzig" };
// 画面: 幅に合わせて段を折り返し、ページの高さは中身に合わせる。scale は Verovio の拡大率 (%)
const ZOOMS = [25, 30, 35, 40, 45, 50, 60];
// 印刷: A4 (Verovio の単位は 0.1 mm)
const PRINT = { pageWidth: 2100, pageHeight: 2970, scale: 40, adjustPageHeight: false };

// Verovio はペダルの線 (line="yes") の始まりと終わりを音符に結び付けるので、同じ音を伸ばしている間に踏み替えると
// 線ごと捨てる。画面と印刷では Ped. と * の記号で描く (ダウンロードする MusicXML は線のまま)
const pedalMarks = (xml: string) => xml.replace(/(<pedal type="[a-z]+") line="yes"/g, '$1 line="no"');

function render(tk: Toolkit, xml: string, options: Record<string, unknown>): string[] {
  tk.setOptions({ ...COMMON, ...options });
  if (!tk.loadData(pedalMarks(xml))) throw new Error(tk.getLog() || "loadData");
  return Array.from({ length: tk.getPageCount() }, (_, i) => tk.renderToSVG(i + 1));
}

export function ScoreViewer({
  pid,
  tid,
  version,
  title,
  initialHandSize = "medium",
  onClose,
}: {
  pid: string;
  tid: string;
  version: string | null | undefined;
  title: string;
  initialHandSize?: HandSize;
  onClose: () => void;
}) {
  const t = useT();
  const [showFingering, setShowFingering] = useState(true);
  const [handSize, setHandSize] = useState<HandSize>(initialHandSize);
  const xml = useQuery({
    queryKey: ["score-xml", pid, tid, version, showFingering, handSize],
    queryFn: () => api.scoreXml(pid, tid, { fingering: showFingering, handSize }),
    staleTime: Infinity,
  });
  const fingeringStats = useQuery({
    queryKey: ["take-fingering", pid, tid, version, handSize],
    queryFn: () => api.takeFingering(pid, tid, handSize),
    staleTime: Infinity,
  });
  const box = useRef<HTMLDivElement>(null);
  const [zoom, setZoom] = useState(3);
  const [width, setWidth] = useState(0);
  const [redraw, setRedraw] = useState(0);
  const [renderState, setRenderState] = useState<{ key: string; pages: string[] | null; error: string | null }>({
    key: "",
    pages: null,
    error: null,
  });
  const [printError, setPrintError] = useState<string | null>(null);
  const renderKey =
    xml.data && width ? `${xml.data.length}:${showFingering ? 1 : 0}:${handSize}:${width}:${zoom}:${redraw}` : "";
  const pages = renderState.key === renderKey ? renderState.pages : null;
  const error = printError ?? (renderState.key === renderKey ? renderState.error : null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // 幅が変わったら段の折り返しを描き直す
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const observer = new ResizeObserver(() => setWidth(Math.round(el.clientWidth / 40) * 40));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!xml.data || !width || !renderKey) return;
    let cancelled = false;
    loadToolkit()
      .then((tk) => {
        if (cancelled) return;
        const scale = ZOOMS[zoom];
        // 画面の幅 (px) がそのまま 1 段の幅になるように、ページの幅を Verovio の単位に直す
        const pageWidth = Math.max(1000, Math.round(((width - 32) * 100) / scale));
        setRenderState({
          key: renderKey,
          pages: render(tk, xml.data, { scale, pageWidth, pageHeight: 60000, adjustPageHeight: true }),
          error: null,
        });
      })
      .catch((e) => {
        if (!cancelled) {
          setRenderState({ key: renderKey, pages: null, error: e instanceof Error ? e.message : String(e) });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [xml.data, width, zoom, redraw, renderKey]);

  const print = async () => {
    if (!xml.data) return;
    setPrintError(null);
    // 窓は先に開く (await の後だとポップアップとして止められる)
    const w = window.open("", "_blank");
    if (!w) return;
    try {
      const tk = await loadToolkit();
      const printed = render(tk, xml.data, PRINT);
      const doc = w.document;
      doc.title = title;
      const style = doc.createElement("style");
      style.textContent =
        `@page{size:A4;margin:0}body{margin:0;background:${colors.printPaper};color:${colors.printInk}}` +
        ".page{width:210mm;height:297mm;break-after:page;overflow:hidden}.page svg{width:100%;height:100%}";
      doc.head.appendChild(style);
      for (const svg of printed) {
        const page = doc.createElement("div");
        page.className = "page";
        page.innerHTML = svg;
        doc.body.appendChild(page);
      }
      w.setTimeout(() => w.print(), 300);
    } catch (e) {
      w.close();
      setPrintError(e instanceof Error ? e.message : String(e));
    } finally {
      setRedraw((n) => n + 1); // 印刷用の設定に変えたので、画面用の設定で描き直す
    }
  };

  return (
    <div className="score-overlay" role="dialog" aria-label={t.score}>
      <div className="score-bar">
        <Icon name="score" size={18} />
        <span className="score-title">{title}</span>
        {fingeringStats.data && (
          <span className="chip" title="Chấm độ khó 5 trục & Công thái học ngón tay Viterbi">
            Độ khó {fingeringStats.data.difficulty.difficulty_score}/10 · Công thái học{" "}
            {fingeringStats.data.fingering.ergonomic_score}/100
          </span>
        )}
        <div className="grow" />
        <button
          type="button"
          className={`btn small ${showFingering ? "primary" : ""}`}
          onClick={() => setShowFingering((v) => !v)}
          title="Bật/tắt đánh số ngón tay tự động (1–5) bằng thuật toán Viterbi"
        >
          Ngón tay: {showFingering ? "Bật" : "Tắt"}
        </button>
        {showFingering && (
          <div className="segmented small" role="group" aria-label="Cỡ bàn tay Viterbi">
            {(
              [
                ["small", "Tay nhỏ"],
                ["medium", "Tay vừa"],
                ["large", "Tay lớn"],
              ] as [HandSize, string][]
            ).map(([sz, lbl]) => (
              <button
                key={sz}
                type="button"
                className={handSize === sz ? "on" : ""}
                onClick={() => setHandSize(sz)}
              >
                {lbl}
              </button>
            ))}
          </div>
        )}
        <button className="icon-btn" onClick={() => setZoom(Math.max(0, zoom - 1))} disabled={zoom === 0} title={t.zoomOut}>
          <Icon name="zoomOut" size={17} />
        </button>
        <button
          className="icon-btn"
          onClick={() => setZoom(Math.min(ZOOMS.length - 1, zoom + 1))}
          disabled={zoom === ZOOMS.length - 1}
          title={t.zoomIn}
        >
          <Icon name="zoomIn" size={17} />
        </button>
        <button className="btn small" onClick={print} disabled={!pages} title={t.printHelp}>
          <Icon name="print" size={15} /> {t.print}
        </button>
        <a
          className="btn small"
          href={urls.takeScore(pid, tid, { fingering: showFingering, handSize })}
          download
        >
          <Icon name="download" size={15} /> MusicXML
        </a>
        <button className="icon-btn" onClick={onClose} title={t.close}>
          <Icon name="close" size={18} />
        </button>
      </div>
      <div className="score-pages" ref={box}>
        {error || xml.isError ? (
          <div className="score-status error">
            {t.scoreRenderFailed}: {error ?? (xml.error as Error).message}
          </div>
        ) : !pages ? (
          <div className="score-status muted">
            <span className="spinner" /> {t.scoreLoading}
          </div>
        ) : (
          pages.map((svg, i) => <div className="score-page" key={i} dangerouslySetInnerHTML={{ __html: svg }} />)
        )}
      </div>
    </div>
  );
}
