import { useEffect, useRef } from "react";
import * as monaco from "monaco-editor/editor/editor.api.js";
import "monaco-editor/languages/definitions/python/register.js";
export default function Source({
  text,
  line,
  previous,
  exception,
}: {
  text: string;
  line: number;
  previous?: number;
  exception: boolean;
}) {
  const el = useRef<HTMLDivElement>(null);
  const ref = useRef<monaco.editor.IStandaloneCodeEditor | null>(null);
  useEffect(() => {
    monaco.editor.defineTheme("pyforix", {
      base: "vs-dark",
      inherit: true,
      rules: [
        { token: "keyword", foreground: "bcadff" },
        { token: "number", foreground: "ffbf81" },
        { token: "string", foreground: "c0eb98" },
        { token: "comment", foreground: "85919f" },
      ],
      colors: {
        "editor.background": "#12151b",
        "editor.foreground": "#e6e9f0",
        "editorLineNumber.foreground": "#738094",
        "editorLineNumber.activeForeground": "#ced8e6",
        "editor.lineHighlightBackground": "#00000000",
        "editor.selectionBackground": "#4a467b",
      },
    });
    const editor = monaco.editor.create(el.current!, {
      value: text,
      language: "python",
      theme: "pyforix",
      lineHeight: 24,
      lineNumbersMinChars: 3,
      folding: false,
      links: false,
      renderLineHighlight: "none",
      domReadOnly: true,
      overviewRulerLanes: 0,
      scrollbar: { verticalScrollbarSize: 7, horizontalScrollbarSize: 7 },
      readOnly: true,
      wordBasedSuggestions: "off",
      occurrencesHighlight: "off",
      selectionHighlight: false,
      hover: { enabled: "off" },
      wordWrap: "on",
      automaticLayout: true,
      minimap: { enabled: false },
      fontSize: 14,
      padding: { top: 14 },
      scrollBeyondLastLine: false,
      ariaLabel: "Recorded Python source",
    });
    ref.current = editor;
    return () => {
      editor.getModel()?.dispose();
      editor.dispose();
    };
  }, [text]);
  useEffect(() => {
    const editor = ref.current!;
    editor.revealLineInCenterIfOutsideViewport(Math.max(1, line));
    const marks = editor.createDecorationsCollection(
      [line, previous]
        .map((n, i) => ({
          range: new monaco.Range(n || 1, 1, n || 1, 1),
          options: {
            isWholeLine: true,
            className: i ? "prior" : exception ? "current fault" : "current",
          },
        }))
        .slice(0, previous && previous !== line ? 2 : 1),
    );
    return () => marks.clear();
  }, [line, previous, text, exception]);
  return <div ref={el} className="editor" />;
}
