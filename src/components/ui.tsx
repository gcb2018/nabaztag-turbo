// Small building blocks shared by the rabbit's pages.
import type { ButtonHTMLAttributes, ReactNode } from "react";

export function cn(...classes: (string | false | null | undefined)[]) {
  return classes.filter(Boolean).join(" ");
}

export const inputClass =
  "w-full rounded-md border border-input bg-background px-2.5 py-2 text-base text-foreground disabled:opacity-50";

export function Button({ plain, className, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { plain?: boolean }) {
  return (
    <button
      type="button"
      {...props}
      className={cn(
        "min-h-11 rounded-lg px-5 py-2 font-semibold transition-opacity disabled:cursor-default disabled:opacity-50",
        plain ? "border border-border bg-transparent text-primary hover:bg-accent" : "bg-primary text-primary-foreground hover:opacity-90",
        className,
      )}
    />
  );
}

export function Card({ className, children, ...props }: { className?: string; children: ReactNode } & React.HTMLAttributes<HTMLElement>) {
  return (
    <section {...props} className={cn("rounded-xl border bg-card p-4 text-card-foreground md:p-5", className)}>
      {children}
    </section>
  );
}

export function Quiet({ children, className }: { children: ReactNode; className?: string }) {
  return <p className={cn("my-1 text-sm text-muted-foreground", className)}>{children}</p>;
}

export function PageTitle({ children }: { children: ReactNode }) {
  return <h1 className="mb-1 text-2xl font-semibold tracking-tight">{children}</h1>;
}

export function Problem({ text }: { text: string }) {
  if (!text) return null;
  return <p role="alert" className="my-2 text-destructive">{text}</p>;
}

export function Tile({ value, label }: { value: string; label: string }) {
  return (
    <div className="rounded-xl border bg-card p-4">
      <b className="block text-3xl font-semibold tabular-nums">{value}</b>
      <span className="text-sm text-muted-foreground">{label}</span>
    </div>
  );
}
