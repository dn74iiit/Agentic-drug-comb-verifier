import { useMemo, useState } from 'react';
import { RotateCcw } from 'lucide-react';
import type { SubgraphEdge, SubgraphNode } from '../types/schema';

interface SubgraphSVGProps {
  nodes: SubgraphNode[];
  edges: SubgraphEdge[];
  drugA: string;
  drugB: string;
}

interface PositionedNode extends SubgraphNode {
  x: number;
  y: number;
}

const NODE_COLORS: Record<
  SubgraphNode['type'],
  { fill: string; stroke: string; text: string; badgeBg: string; label: string }
> = {
  drug: {
    fill: '#eff6ff',
    stroke: '#2563eb',
    text: '#1e3a8a',
    badgeBg: 'bg-blue-50 text-blue-800 border-blue-200',
    label: 'Drug',
  },
  target: {
    fill: '#faf5ff',
    stroke: '#9333ea',
    text: '#581c87',
    badgeBg: 'bg-purple-50 text-purple-800 border-purple-200',
    label: 'Target Protein',
  },
  ad_gene: {
    fill: '#fff1f2',
    stroke: '#e11d48',
    text: '#881337',
    badgeBg: 'bg-rose-50 text-rose-800 border-rose-200',
    label: 'Agora AD Gene',
  },
};

const WIDTH = 740;
const HEIGHT = 330;

function computeInitialPositions(
  nodes: SubgraphNode[],
  edges: SubgraphEdge[],
  drugA: string,
  drugB: string
): Record<string, { x: number; y: number }> {
  const positions: Record<string, { x: number; y: number }> = {};

  const drugs = nodes.filter((n) => n.type === 'drug');
  const targets = nodes.filter((n) => n.type === 'target');
  const adGenes = nodes.filter((n) => n.type === 'ad_gene');

  const drugALower = drugA.toLowerCase();
  const drugBLower = drugB.toLowerCase();

  // Place Drug A on far left, Drug B on far right (or stack left if only 1 drug)
  const drugANode = drugs.find((d) => d.id.toLowerCase() === drugALower) ?? drugs[0];
  const drugBNode = drugs.find(
    (d) => d.id.toLowerCase() === drugBLower && d.id !== drugANode?.id
  ) ?? drugs.find((d) => d.id !== drugANode?.id);

  if (drugANode) {
    positions[drugANode.id] = { x: 92, y: HEIGHT / 2 };
  }
  if (drugBNode) {
    positions[drugBNode.id] = { x: WIDTH - 92, y: HEIGHT / 2 };
  }
  drugs.forEach((d, i) => {
    if (!positions[d.id]) {
      positions[d.id] = { x: 92, y: 80 + i * 70 };
    }
  });

  // Classify targets by whether they touch Drug A, Drug B, or both
  const adj = new Map<string, Set<string>>();
  for (const e of edges) {
    if (!adj.has(e.source)) adj.set(e.source, new Set());
    if (!adj.has(e.target)) adj.set(e.target, new Set());
    adj.get(e.source)!.add(e.target);
    adj.get(e.target)!.add(e.source);
  }

  const leftTargets: SubgraphNode[] = [];
  const rightTargets: SubgraphNode[] = [];
  const sharedTargets: SubgraphNode[] = [];

  for (const t of targets) {
    const neighbors = adj.get(t.id) ?? new Set();
    const hitsA = drugANode ? neighbors.has(drugANode.id) : false;
    const hitsB = drugBNode ? neighbors.has(drugBNode.id) : false;
    if (hitsA && hitsB) {
      sharedTargets.push(t);
    } else if (hitsB) {
      rightTargets.push(t);
    } else {
      leftTargets.push(t);
    }
  }

  const placeColumn = (list: SubgraphNode[], x: number, yStart = 60, yEnd = HEIGHT - 50) => {
    if (list.length === 0) return;
    if (list.length === 1) {
      positions[list[0].id] = { x, y: (yStart + yEnd) / 2 };
      return;
    }
    const step = (yEnd - yStart) / (list.length - 1);
    list.forEach((n, idx) => {
      positions[n.id] = { x, y: yStart + idx * step };
    });
  };

  placeColumn(leftTargets, 232, 72, HEIGHT - 72);
  placeColumn(rightTargets, WIDTH - 232, 72, HEIGHT - 72);

  if (sharedTargets.length > 0 && adGenes.length > 0) {
    placeColumn(sharedTargets, WIDTH / 2, 56, 130);
    placeColumn(adGenes, WIDTH / 2, 185, HEIGHT - 52);
  } else {
    placeColumn(sharedTargets, WIDTH / 2, 72, HEIGHT - 72);
    placeColumn(adGenes, WIDTH / 2, 72, HEIGHT - 72);
  }

  return positions;
}

export function SubgraphSVG({ nodes, edges, drugA, drugB }: SubgraphSVGProps) {
  const defaultPositions = useMemo(
    () => computeInitialPositions(nodes, edges, drugA, drugB),
    [nodes, edges, drugA, drugB]
  );

  const [dragOverrides, setDragOverrides] = useState<Record<string, { x: number; y: number }>>({});
  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null);
  const [hoveredEdgeIdx, setHoveredEdgeIdx] = useState<number | null>(null);
  const [draggingId, setDraggingId] = useState<string | null>(null);

  const nodePositions: Record<string, { x: number; y: number }> = {
    ...defaultPositions,
    ...dragOverrides,
  };

  const positionedNodes: PositionedNode[] = nodes.map((n) => ({
    ...n,
    ...(nodePositions[n.id] ?? { x: WIDTH / 2, y: HEIGHT / 2 }),
  }));

  const activeEdge = hoveredEdgeIdx !== null ? edges[hoveredEdgeIdx] : null;

  const connectedToHoveredNode = useMemo(() => {
    if (!hoveredNodeId) return null;
    const set = new Set<string>([hoveredNodeId]);
    for (const e of edges) {
      if (e.source === hoveredNodeId) set.add(e.target);
      if (e.target === hoveredNodeId) set.add(e.source);
    }
    return set;
  }, [hoveredNodeId, edges]);

  function handlePointerMove(e: React.PointerEvent<SVGSVGElement>) {
    if (!draggingId) return;
    const svg = e.currentTarget;
    const rect = svg.getBoundingClientRect();
    const scaleX = WIDTH / rect.width;
    const scaleY = HEIGHT / rect.height;
    const x = Math.max(55, Math.min(WIDTH - 55, (e.clientX - rect.left) * scaleX));
    const y = Math.max(36, Math.min(HEIGHT - 36, (e.clientY - rect.top) * scaleY));
    setDragOverrides((prev) => ({
      ...prev,
      [draggingId]: { x, y },
    }));
  }

  const hasCustomLayout = Object.keys(dragOverrides).length > 0;

  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3">
      {/* Top interactive status bar */}
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-2 min-h-[24px]">
          {activeEdge ? (
            <span className="inline-flex items-center gap-1.5 rounded-md border border-sky-200 bg-sky-50 px-2.5 py-1 font-mono text-sky-900">
              <span>{activeEdge.source}</span>
              <span className="text-sky-600">—[{activeEdge.relation}]→</span>
              <span>{activeEdge.target}</span>
            </span>
          ) : hoveredNodeId ? (
            <span className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-2.5 py-1 font-mono text-slate-800">
              Node: <strong>{hoveredNodeId}</strong> (drag to reposition or hover edges for relation type)
            </span>
          ) : (
            <span className="text-slate-500">
              Hover any edge to inspect PrimeKG relation type · Drag nodes to adjust layout
            </span>
          )}
        </div>

        {hasCustomLayout && (
          <button
            type="button"
            onClick={() => setDragOverrides({})}
            className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100"
          >
            <RotateCcw className="h-3 w-3" />
            Reset Layout
          </button>
        )}
      </div>

      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        className="w-full h-auto rounded-lg border border-slate-200 bg-white select-none touch-none"
        onPointerMove={handlePointerMove}
        onPointerUp={() => setDraggingId(null)}
        onPointerLeave={() => setDraggingId(null)}
      >
        <defs>
          <marker
            id="arrow-muted"
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M 0 1.5 L 8 5 L 0 8.5 z" fill="#94a3b8" />
          </marker>
          <marker
            id="arrow-active"
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M 0 1.5 L 8 5 L 0 8.5 z" fill="#0284c7" />
          </marker>
        </defs>

        {/* Edges */}
        {edges.map((edge, idx) => {
          const src = nodePositions[edge.source];
          const dst = nodePositions[edge.target];
          if (!src || !dst) return null;

          const isEdgeHovered = hoveredEdgeIdx === idx;
          const touchesHoveredNode =
            hoveredNodeId !== null &&
            (edge.source === hoveredNodeId || edge.target === hoveredNodeId);
          const isHighlighted = isEdgeHovered || touchesHoveredNode;
          const isDimmed =
            (hoveredNodeId !== null && !touchesHoveredNode) ||
            (hoveredEdgeIdx !== null && !isEdgeHovered);

          const dx = dst.x - src.x;
          const dy = dst.y - src.y;
          const dist = Math.hypot(dx, dy) || 1;
          // Shorten slightly at endpoints so arrows stop cleanly outside pills
          const pad = 28;
          const x1 = src.x + (dx / dist) * pad;
          const y1 = src.y + (dy / dist) * pad;
          const x2 = dst.x - (dx / dist) * pad;
          const y2 = dst.y - (dy / dist) * pad;

          const mx = (src.x + dst.x) / 2;
          const my = (src.y + dst.y) / 2;

          return (
            <g
              key={`${edge.source}-${edge.target}-${edge.relation}-${idx}`}
              onMouseEnter={() => setHoveredEdgeIdx(idx)}
              onMouseLeave={() => setHoveredEdgeIdx(null)}
              className="cursor-pointer"
            >
              {/* Invisible thick hit target */}
              <line
                x1={src.x}
                y1={src.y}
                x2={dst.x}
                y2={dst.y}
                stroke="transparent"
                strokeWidth={16}
              />
              <line
                x1={x1}
                y1={y1}
                x2={x2}
                y2={y2}
                stroke={isHighlighted ? '#0284c7' : '#94a3b8'}
                strokeWidth={isHighlighted ? 2.75 : 1.75}
                strokeDasharray={edge.relation === 'protein_protein' ? '5 4' : undefined}
                opacity={isDimmed ? 0.25 : 0.95}
                markerEnd={isHighlighted ? 'url(#arrow-active)' : 'url(#arrow-muted)'}
              />
              {isEdgeHovered && (
                <g transform={`translate(${mx}, ${my - 10})`}>
                  <rect
                    x={-58}
                    y={-12}
                    width={116}
                    height={20}
                    rx={6}
                    fill="#0f172a"
                  />
                  <text
                    textAnchor="middle"
                    y={2}
                    fill="#ffffff"
                    fontSize={10}
                    fontFamily="ui-monospace, monospace"
                  >
                    {edge.relation}
                  </text>
                </g>
              )}
            </g>
          );
        })}

        {/* Nodes */}
        {positionedNodes.map((node) => {
          const style = NODE_COLORS[node.type];
          const isHovered = hoveredNodeId === node.id;
          const isActiveEdgeEnd =
            activeEdge !== null &&
            (activeEdge.source === node.id || activeEdge.target === node.id);
          const isDimmed =
            (connectedToHoveredNode !== null && !connectedToHoveredNode.has(node.id)) ||
            (activeEdge !== null && !isActiveEdgeEnd);

          const labelWidth = Math.max(76, Math.min(144, node.id.length * 8.2 + 24));
          const rx = labelWidth / 2;

          return (
            <g
              key={node.id}
              transform={`translate(${node.x}, ${node.y})`}
              opacity={isDimmed ? 0.35 : 1}
              className="cursor-grab active:cursor-grabbing"
              onMouseEnter={() => setHoveredNodeId(node.id)}
              onMouseLeave={() => setHoveredNodeId(null)}
              onPointerDown={(e) => {
                e.stopPropagation();
                setDraggingId(node.id);
              }}
            >
              <rect
                x={-rx}
                y={-20}
                width={labelWidth}
                height={40}
                rx={20}
                fill={style.fill}
                stroke={style.stroke}
                strokeWidth={isHovered || isActiveEdgeEnd ? 3 : 2}
              />
              <text
                textAnchor="middle"
                y={-2}
                fill={style.text}
                fontSize={12}
                fontWeight={700}
                fontFamily="ui-monospace, monospace"
              >
                {node.id.length > 15 ? `${node.id.slice(0, 14)}…` : node.id}
              </text>
              <text
                textAnchor="middle"
                y={12}
                fill={style.stroke}
                fontSize={9.5}
                fontWeight={600}
              >
                {style.label}
              </text>
            </g>
          );
        })}
      </svg>

      {/* Legend */}
      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
        <div className="flex flex-wrap items-center gap-3">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-3 w-3 rounded-full border-2 border-blue-600 bg-blue-50" />
            Drug
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-3 w-3 rounded-full border-2 border-purple-600 bg-purple-50" />
            Target Protein
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-3 w-3 rounded-full border-2 border-rose-600 bg-rose-50" />
            Agora AD Gene
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-3 font-mono text-[11px] text-slate-500">
          <span>── solid: drug_protein</span>
          <span>- - dashed: protein_protein</span>
        </div>
      </div>
    </div>
  );
}
