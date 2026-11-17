import React from "react";
import "./workspace-surface.css";
export function FunctionPage({ title, actions, children, className = "" }: { title: string; actions?: React.ReactNode; children: React.ReactNode; className?: string }): React.ReactElement {
  return <section className={`tr-function-page ${className}`.trim()}><header className="tr-function-header"><h1>{title}</h1><div className="tr-function-actions">{actions}</div></header><div className="tr-function-body">{children}</div></section>;
}
