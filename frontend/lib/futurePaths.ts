import type { SelfCard } from "./types";

export function futurePathTitle(name: string): string {
  return name.replace(/^(?:(?:the\s+)?(?:future\s+)?self|the one)\s+who\s+/i, "").trim() || name;
}

export function buildFuturePaths(futures: SelfCard[]) {
  const byId = new Map(futures.map((future) => [future.id, future]));
  const children = new Map<string, SelfCard[]>();
  const roots: SelfCard[] = [];

  for (const future of futures) {
    const parentId = future.parentSelfId;
    if (parentId && parentId !== future.id && byId.has(parentId)) {
      const siblings = children.get(parentId) ?? [];
      siblings.push(future);
      children.set(parentId, siblings);
    } else {
      roots.push(future);
    }
  }
  return { byId, children, roots };
}

export function traceFuturePath(byId: Map<string, SelfCard>, id: string | null): SelfCard[] {
  const path: SelfCard[] = [];
  const visited = new Set<string>();
  let node = id ? byId.get(id) : undefined;
  while (node && !visited.has(node.id)) {
    path.unshift(node);
    visited.add(node.id);
    node = node.parentSelfId ? byId.get(node.parentSelfId) : undefined;
  }
  return path;
}
