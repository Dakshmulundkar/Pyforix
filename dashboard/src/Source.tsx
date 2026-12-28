import { useEffect, useRef } from "react";
import * as monaco from "monaco-editor/editor/editor.api.js";
import "monaco-editor/languages/definitions/python/register.js";
import Worker from "monaco-editor/editor/editor.worker.js?worker";
Object.assign(self, { MonacoEnvironment: { getWorker: () => new Worker() } });
export default function Source({
  text,
  line,
  previous,
}: {
  text: string;
  line: number;
  previous?: number;
}) {
  const el = useRef<HTMLDivElement>(null);
  const ref = useRef<monaco.editor.IStandaloneCodeEditor | null>(null);
  useEffect(() => {
    const editor = monaco.editor.create(el.current!, {
      value: text,
      language: "python",
      theme: "vs-dark",
      readOnly: true,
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
          options: { isWholeLine: true, className: i ? "prior" : "current" },
        }))
        .slice(0, previous && previous !== line ? 2 : 1),
    );
    return () => marks.clear();
  }, [line, previous, text]);
  return <div ref={el} className="editor" />;
}
