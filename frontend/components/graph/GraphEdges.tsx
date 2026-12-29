"use client";

// An edge drawn along ELK's route (layout.ts). Once either end has been
// dragged the route is stale, so it falls back to React Flow's own smooth
// step path until the next layout.

import { BaseEdge, EdgeLabelRenderer, getSmoothStepPath, type EdgeProps } from "@xyflow/react";

import type { RoutedEdge } from "./layout";

// How far a handle may be from the route's end before the route is stale.
const SLACK = 3;
const RADIUS = 10;

type Point = { x: number; y: number };

// An orthogonal polyline with its corners rounded.
function roundedPath(points: Point[]): string {
  let d = `M ${points[0].x} ${points[0].y}`;
  for (let i = 1; i < points.length - 1; i++) {
    const [a, b, c] = [points[i - 1], points[i], points[i + 1]];
    const r = Math.min(RADIUS, Math.hypot(b.x - a.x, b.y - a.y) / 2, Math.hypot(c.x - b.x, c.y - b.y) / 2);
    const inX = b.x - Math.sign(b.x - a.x) * r;
    const inY = b.y - Math.sign(b.y - a.y) * r;
    const outX = b.x + Math.sign(c.x - b.x) * r;
    const outY = b.y + Math.sign(c.y - b.y) * r;
    d += ` L ${inX} ${inY} Q ${b.x} ${b.y} ${outX} ${outY}`;
  }
  const last = points[points.length - 1];
  return `${d} L ${last.x} ${last.y}`;
}

export function RoutedEdgeView(props: EdgeProps<RoutedEdge>) {
  const { sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, data, markerEnd, style } = props;
  const points = data?.points;
  const first = points?.[0];
  const last = points?.[points.length - 1];
  const fits =
    !!first &&
    !!last &&
    Math.hypot(first.x - sourceX, first.y - sourceY) <= SLACK &&
    Math.hypot(last.x - targetX, last.y - targetY) <= SLACK;

  let path: string;
  let labelX: number;
  let labelY: number;
  if (fits && points && data?.labelAt) {
    path = roundedPath(points);
    ({ x: labelX, y: labelY } = data.labelAt);
  } else if (fits && points) {
    path = roundedPath(points);
    const mid = points[Math.floor(points.length / 2)];
    [labelX, labelY] = [mid.x, mid.y];
  } else {
    [path, labelX, labelY] = getSmoothStepPath({
      sourceX,
      sourceY,
      targetX,
      targetY,
      sourcePosition,
      targetPosition,
      borderRadius: RADIUS,
    });
  }

  return (
    <>
      <BaseEdge path={path} markerEnd={markerEnd} style={style} />
      {data?.label && (
        <EdgeLabelRenderer>
          <span
            className={`graph-edge-label${data.fresh ? " fresh" : ""}`}
            style={{ transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)` }}
          >
            {data.label}
          </span>
        </EdgeLabelRenderer>
      )}
    </>
  );
}

export const EDGE_TYPES = { routed: RoutedEdgeView };
