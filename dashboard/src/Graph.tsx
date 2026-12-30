import { ReactFlow, Background, Controls, Position } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import type { Call } from "./Metrics";
import { layoutCalls } from "./data";

export default function Graph({
  calls,
  jump,
}: {
  calls: Call[];
  jump: (seq: number) => void;
}) {
  const layout = layoutCalls(calls);
  return (
    <div className="graph">
      <ReactFlow
        key={calls.map((c) => c.id).join()}
        colorMode="dark"
        fitView
        fitViewOptions={{ maxZoom: 1.1 }}
        nodesDraggable={false}
        nodesConnectable={false}
        minZoom={0.05}
        nodes={calls.map((c) => ({
          id: c.id,
          position: layout.get(c.id)!,
          sourcePosition: Position.Right,
          targetPosition: Position.Left,
          className: c.exceptions ? "hasError" : "",
          data: {
            label: (
              <>
                <b>{c.function_name}</b>
                <span>
                  #{c.entered_seq} ·{" "}
                  {c.inclusive_ns == null
                    ? "Untimed"
                    : (c.inclusive_ns / 1e6).toFixed(2) + " ms"}
                  {c.exceptions ? " · " + c.exceptions + " exceptions" : ""}
                </span>
              </>
            ),
          },
        }))}
        edges={calls
          .filter((c) => c.parent_id && layout.has(c.parent_id))
          .map((c) => ({
            id: c.id,
            source: c.parent_id!,
            target: c.id,
            style: {
              stroke: c.exceptions ? "#ff818c" : "#8279b2",
              strokeWidth: 1.5,
            },
          }))}
        onNodeClick={(_, node) =>
          jump(calls.find((c) => c.id === node.id)!.entered_seq)
        }
      >
        <Background />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}
