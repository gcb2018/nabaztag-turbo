"use client";

import { useState, useEffect } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ChevronRight, Menu, X } from "lucide-react";
import { useSwipeDrawer } from "./swipe-drawer";

function cn(...classes: (string | boolean | null | undefined)[]): string {
  return classes.filter(Boolean).join(" ");
}

export type NavChild = {
  href: string;
  label: string;
  icon?: React.ElementType;
};

export type NavItem = {
  href: string;
  label: string;
  icon?: React.ElementType;
  badge?: number;
  children?: NavChild[];
};

export interface NavShellProps {
  title: string;
  navItems: NavItem[];
  footer?: React.ReactNode;
}

function matchesPath(pathname: string, href: string): boolean {
  const path = href.split("?")[0];
  return pathname === path || pathname.startsWith(path + "/");
}

function NavItemRow({
  item,
  pathname,
  onNavigate,
}: {
  item: NavItem;
  pathname: string;
  onNavigate?: () => void;
}) {
  const isActive = matchesPath(pathname, item.href);
  const isChildActive =
    item.children?.some((c) => matchesPath(pathname, c.href)) ?? false;
  const [open, setOpen] = useState(isActive || isChildActive);

  useEffect(() => {
    if (isActive || isChildActive) setOpen(true);
  }, [isActive, isChildActive]);

  if (!item.children) {
    return (
      <Link
        href={item.href}
        onClick={onNavigate}
        className={cn(
          "flex items-center gap-3 px-3 py-2 rounded-md text-sm transition-colors",
          isActive
            ? "bg-sidebar-accent text-sidebar-accent-foreground font-medium"
            : "text-sidebar-foreground hover:bg-sidebar-accent/50"
        )}
      >
        {item.icon && <item.icon className="h-4 w-4 shrink-0" />}
        <span className="flex-1">{item.label}</span>
        {item.badge != null && item.badge > 0 && (
          <span
            role="status"
            className="ml-auto min-w-[1.25rem] rounded-full bg-primary px-1.5 py-0.5 text-center text-[10px] font-medium leading-none text-primary-foreground"
          >
            {item.badge}
          </span>
        )}
      </Link>
    );
  }

  return (
    <div>
      <div className="flex items-center">
        <Link
          href={item.href}
          onClick={onNavigate}
          className={cn(
            "flex flex-1 items-center gap-3 px-3 py-2 rounded-md text-sm transition-colors",
            isActive && !isChildActive
              ? "bg-sidebar-accent text-sidebar-accent-foreground font-medium"
              : isChildActive
              ? "text-sidebar-accent-foreground font-medium"
              : "text-sidebar-foreground hover:bg-sidebar-accent/50"
          )}
        >
          {item.icon && <item.icon className="h-4 w-4 shrink-0" />}
          {item.label}
        </Link>
        <button
          onClick={() => setOpen((o) => !o)}
          className="p-2 rounded-md text-sidebar-foreground hover:bg-sidebar-accent/50 transition-colors"
        >
          <ChevronRight
            className={cn("h-3.5 w-3.5 transition-transform duration-200", open && "rotate-90")}
          />
        </button>
      </div>
      {open && (
        <div className="ml-4 mt-0.5 border-l border-sidebar-border pl-3 space-y-0.5">
          {item.children.map((child) => {
            const childActive = matchesPath(pathname, child.href);
            return (
              <Link
                key={child.href}
                href={child.href}
                onClick={onNavigate}
                className={cn(
                  "flex items-center gap-2.5 px-2 py-1.5 rounded-md text-xs transition-colors",
                  childActive
                    ? "bg-sidebar-accent text-sidebar-accent-foreground font-medium"
                    : "text-sidebar-foreground/70 hover:text-sidebar-foreground hover:bg-sidebar-accent/50"
                )}
              >
                {child.icon && <child.icon className="h-3.5 w-3.5 shrink-0" />}
                {child.label}
              </Link>
            );
          })}
        </div>
      )}
    </div>
  );
}

const SIDEBAR_W = 256;
const OPEN_ZONE = 40;

export function NavShell({ title, navItems, footer }: NavShellProps) {
  const [open, setOpen] = useState(false);
  const pathname = usePathname();

  useEffect(() => { setOpen(false); }, [pathname]);

  const { dragging, drawerStyle: sidebarStyle, backdropStyle } = useSwipeDrawer({
    open,
    setOpen,
    width: SIDEBAR_W,
    openZone: OPEN_ZONE,
  });

  useEffect(() => {
    document.body.style.overflow = (open || dragging) ? "hidden" : "";
    return () => { document.body.style.overflow = ""; };
  }, [open, dragging]);

  return (
    <>
      {/* Mobile top header */}
      <header className="fixed top-0 inset-x-0 z-30 h-12 bg-background border-b flex items-center px-4 gap-3 md:hidden">
        <button
          onClick={() => setOpen(true)}
          className="p-1.5 rounded-md hover:bg-accent transition-colors"
          aria-label="Open menu"
        >
          <Menu className="h-5 w-5" />
        </button>
        <span className="font-semibold text-sm">{title}</span>
      </header>

      {/* Backdrop */}
      <div
        className={cn(
          "fixed inset-0 z-40 bg-black/60 md:hidden transition-opacity duration-200",
          open ? "opacity-100 pointer-events-auto" : "opacity-0 pointer-events-none"
        )}
        style={backdropStyle}
        onClick={() => setOpen(false)}
      />

      {/* Sidebar */}
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-50 w-64 border-r bg-sidebar flex flex-col",
          "md:w-56 md:z-40 md:translate-x-0",
          !dragging && "transition-transform duration-200 ease-in-out",
          open ? "translate-x-0" : "-translate-x-full md:translate-x-0"
        )}
        style={sidebarStyle}
      >
        <div className="p-4 border-b flex items-center justify-between">
          <h1 className="font-semibold text-sm tracking-tight text-sidebar-foreground hidden md:block">
            {title}
          </h1>
          <button
            onClick={() => setOpen(false)}
            className="p-1 rounded-md hover:bg-sidebar-accent/50 transition-colors md:hidden"
            aria-label="Close menu"
          >
            <X className="h-4 w-4 text-sidebar-foreground" />
          </button>
        </div>
        <nav className="flex-1 p-2 space-y-0.5 overflow-y-auto">
          {navItems.map((item) => (
            <NavItemRow
              key={item.href}
              item={item}
              pathname={pathname}
              onNavigate={() => setOpen(false)}
            />
          ))}
        </nav>
        {footer && (
          <div className="border-t border-sidebar-border p-3">
            {footer}
          </div>
        )}
      </aside>
    </>
  );
}
