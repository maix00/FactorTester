import React from "react";
import "./workspace-surface.css";

export function FunctionPageHeader({title, actions}: {title: string; actions?: React.ReactNode}): React.ReactElement {
  return <header className="tr-function-header">
    <h1>{title}</h1>
    {actions ? <div className="tr-function-actions">{actions}</div> : null}
  </header>;
}

export function FunctionPage({ title, actions, children, className = "" }: { title: string; actions?: React.ReactNode; children: React.ReactNode; className?: string }): React.ReactElement {
  return <section className={`tr-function-page ${className}`.trim()}>
    <FunctionPageHeader title={title} actions={actions} />
    <div className="tr-function-body">{children}</div>
  </section>;
}
