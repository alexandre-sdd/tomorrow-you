"use client";

import { useMemo } from "react";
import { buildFuturePaths, futurePathTitle, traceFuturePath } from "@/lib/futurePaths";
import { getTimeHorizonLabel } from "@/lib/timeHorizon";
import type { SelfCard } from "@/lib/types";

interface SelfSelectionScreenProps {
  futureSelves: SelfCard[];
  activeSelfId: string | null;
  dilemma?: string;
  notice?: string;
  onBackToProfile?: () => void;
  onSelectSelf: (selfId: string) => void;
  onStartConversation: () => void;
}

export function SelfSelectionScreen({
  futureSelves, activeSelfId, dilemma, notice, onBackToProfile, onSelectSelf, onStartConversation,
}: SelfSelectionScreenProps) {
  const tree = useMemo(() => buildFuturePaths(futureSelves), [futureSelves]);
  const path = traceFuturePath(tree.byId, activeSelfId);
  const selected = path.at(-1);

  function renderChoices(options: SelfCard[], selectedAtTier?: string) {
    return (
      <ul className="path-choices" aria-label="Available paths" data-many={options.length > 3}>
        {options.map((option) => {
          const title = futurePathTitle(option.name);
          const branchCount = tree.children.get(option.id)?.length ?? 0;
          return (
            <li key={option.id} className="path-choice">
              <button
                type="button"
                className="path-node"
                aria-pressed={selected?.id === option.id}
                data-on-path={selectedAtTier === option.id}
                onClick={() => onSelectSelf(option.id)}
              >
                <span className="path-node-mark" aria-hidden="true">
                  {option.avatarUrl ? <img src={option.avatarUrl} alt="" /> : <span />}
                </span>
                <span className="path-node-name">{title}</span>
                <span className="path-node-meta">{getTimeHorizonLabel(option.depthLevel)}</span>
                {branchCount > 0 ? <span className="path-child-count">{branchCount} {branchCount === 1 ? "branch" : "branches"}</span> : null}
              </button>
            </li>
          );
        })}
      </ul>
    );
  }

  return (
    <section className="exploration-screen">
      <header className="exploration-heading">
        <div>
          <h1>Choose a path</h1>
          {dilemma ? <p>{dilemma}</p> : null}
        </div>
        {onBackToProfile ? (
          <button type="button" className="ghost-button exploration-back" onClick={onBackToProfile}>
            Your profile
          </button>
        ) : null}
      </header>
      {notice ? <p className="exploration-notice" role="status">{notice}</p> : null}

      <div className="path-layout">
        <div className="path-map" aria-label="Future path map">
          <div className="path-origin">
            <span className="path-origin-mark" aria-hidden="true" />
            You today
          </div>
          {tree.roots.length ? renderChoices(tree.roots, path[0]?.id) : (
            <p className="path-map-empty">No future paths are available yet.</p>
          )}
          {path.map((node, index) => {
            const options = tree.children.get(node.id);
            return options?.length ? (
              <section className="path-extension" key={node.id}>
                <h2>Branches from {futurePathTitle(node.name)}</h2>
                {renderChoices(options, path[index + 1]?.id)}
              </section>
            ) : null;
          })}
        </div>

        <aside className="path-preview" aria-label="Path preview" aria-live="polite">
          {selected ? (
            <>
              <p className="path-preview-time">{getTimeHorizonLabel(selected.depthLevel)}</p>
              <h2>{futurePathTitle(selected.name)}</h2>
              {selected.branchDecision ? <p className="path-preview-decision">{selected.branchDecision}</p> : null}
              <dl>
                <div><dt>What you prioritize</dt><dd>{selected.optimizationGoal}</dd></div>
                <div><dt>The trade-off</dt><dd>{selected.tradeOff}</dd></div>
              </dl>
              <button type="button" onClick={onStartConversation}>Talk to this future self <span aria-hidden="true">↗</span></button>
            </>
          ) : (
            <div className="path-preview-empty">
              <h2>Explore your options</h2>
              <p>Choose a node to see what this path prioritizes and what you might give up.</p>
            </div>
          )}
        </aside>
      </div>
    </section>
  );
}
